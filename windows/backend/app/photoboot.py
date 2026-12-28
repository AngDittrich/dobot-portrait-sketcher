"""Cliente firmado de PhotoBootServer.

La cabina se registra una vez con la contraseña compartida de los tótems.
Después cada pedido va firmado. La contraseña no se guarda. La llave privada
vive en `data/device-key.pem` con permisos de solo el dueño.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
KEY_PATH = DATA_DIR / "device-key.pem"
IDENTITY_PATH = DATA_DIR / "device.json"
DEFAULT_BASE_URL = "https://110-238-85-51.sslip.io"


class PhotoBootError(RuntimeError):
    def __init__(self, message: str, code: str | None = None, http_code: int | None = None):
        super().__init__(message)
        self.code = code
        self.http_code = http_code


def canonical_string(method: str, resource: str, timestamp: str, nonce: str, body_hash: str) -> str:
    return "\n".join([method.upper(), resource, timestamp, nonce, body_hash])


def sha256_hex(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def load_identity() -> dict[str, str]:
    data = _read_json(IDENTITY_PATH)
    base_url = str(data.get("baseUrl") or "").strip().rstrip("/") or DEFAULT_BASE_URL
    device_id = str(data.get("deviceId") or "").strip()
    return {"baseUrl": base_url, "deviceId": device_id}


def save_base_url(base_url: str) -> dict[str, str]:
    identity = load_identity()
    cleaned = base_url.strip().rstrip("/") or DEFAULT_BASE_URL
    if not cleaned.startswith("https://") and not cleaned.startswith("http://"):
        raise PhotoBootError("la URL del servidor debe empezar por http:// o https://")
    identity["baseUrl"] = cleaned
    _write_identity(identity)
    return identity


def enrolled() -> bool:
    identity = load_identity()
    return identity["deviceId"].startswith("dev_") and KEY_PATH.is_file()


def public_key_pem() -> str:
    key = _load_or_create_key()
    pem = key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return pem.decode("ascii")


def enroll(password: str) -> str:
    """Registra la llave pública. La contraseña se envía y no se escribe en disco."""
    password = password.strip()
    if len(password) < 8 or len(password) > 64:
        raise PhotoBootError("la contraseña debe tener entre 8 y 64 caracteres", code="validation_error")
    body = json.dumps({"password": password, "publicKeyPem": public_key_pem()}).encode("utf-8")
    payload = _open("POST", "/v1/devices/enroll", body, sign=False)
    device_id = str(payload.get("deviceId") or "")
    if not device_id.startswith("dev_"):
        raise PhotoBootError("el servidor no devolvió un deviceId")
    identity = load_identity()
    identity["deviceId"] = device_id
    _write_identity(identity)
    return device_id


def sketch(model_id: str, prompt: str, jpeg: bytes, timeout_s: float) -> tuple[bytes, dict]:
    if not enrolled():
        raise PhotoBootError("la cabina no está registrada en el servidor", code="unknown_device")
    body = json.dumps(
        {
            "modelId": model_id,
            "prompt": prompt,
            "imageBase64": base64.b64encode(jpeg).decode("ascii"),
        },
        separators=(",", ":"),
    ).encode("utf-8")
    payload = _open("POST", "/v1/sketches", body, sign=True, timeout_s=timeout_s)
    image_b64 = payload.get("imageBase64")
    if not isinstance(image_b64, str) or not image_b64:
        raise PhotoBootError("el servidor no devolvió el boceto")
    return base64.b64decode(image_b64), {
        "provider": "photoboot",
        "model": payload.get("modelId") or model_id,
        "cost_usd": payload.get("costUsd"),
    }


def sign_headers(method: str, resource: str, body: bytes, timestamp: str | None = None, nonce: str | None = None) -> dict[str, str]:
    identity = load_identity()
    device_id = identity["deviceId"]
    if not device_id.startswith("dev_"):
        raise PhotoBootError("la cabina no está registrada en el servidor", code="unknown_device")
    stamp = timestamp or str(int(time.time()))
    nonce_value = nonce or uuid.uuid4().hex
    payload = canonical_string(method, resource, stamp, nonce_value, sha256_hex(body)).encode("utf-8")
    signature = _load_or_create_key().sign(payload, ec.ECDSA(hashes.SHA256()))
    return {
        "X-Device-Id": device_id,
        "X-Timestamp": stamp,
        "X-Nonce": nonce_value,
        "X-Signature": base64.b64encode(signature).decode("ascii"),
    }


def _open(method: str, path: str, body: bytes, sign: bool, timeout_s: float = 20) -> dict:
    identity = load_identity()
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if sign:
        headers.update(sign_headers(method, path, body))
    request = urllib.request.Request(
        identity["baseUrl"] + path,
        data=body if method != "GET" else None,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        code = None
        message = f"HTTP {exc.code}"
        try:
            parsed = json.loads(detail)
            error = parsed.get("error") if isinstance(parsed, dict) else None
            if isinstance(error, dict):
                code = error.get("code")
                message = str(error.get("message") or message)
        except ValueError:
            if detail:
                message = detail[:180]
        raise PhotoBootError(message, code=code if isinstance(code, str) else None, http_code=exc.code) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise PhotoBootError(f"sin respuesta del servidor ({exc})") from exc
    try:
        parsed = json.loads(raw) if raw else {}
    except ValueError as exc:
        raise PhotoBootError("el servidor devolvió una respuesta ilegible") from exc
    if not isinstance(parsed, dict):
        raise PhotoBootError("el servidor devolvió una respuesta ilegible")
    return parsed


def _load_or_create_key() -> ec.EllipticCurvePrivateKey:
    if KEY_PATH.is_file():
        loaded = serialization.load_pem_private_key(KEY_PATH.read_bytes(), password=None)
        if not isinstance(loaded, ec.EllipticCurvePrivateKey):
            raise PhotoBootError("la llave de la cabina no es EC")
        _restrict(KEY_PATH)
        return loaded
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    KEY_PATH.write_bytes(pem)
    _restrict(KEY_PATH)
    return key


def _write_identity(identity: dict[str, str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    IDENTITY_PATH.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
    _restrict(IDENTITY_PATH)


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _restrict(path: Path) -> None:
    """Solo el dueño lee la llave y la identidad. En Windows chmod es parcial."""
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    if os.name == "nt":
        user = os.environ.get("USERNAME") or ""
        if user:
            import subprocess

            subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(R,W)"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

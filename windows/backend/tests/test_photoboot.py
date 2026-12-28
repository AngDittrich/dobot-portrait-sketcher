"""Registro y firma de la cabina, con el mismo contrato que el tótem Android."""

import json
import os
import stat
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import photoboot  # noqa: E402


@pytest.fixture
def device_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(photoboot, "DATA_DIR", tmp_path)
    monkeypatch.setattr(photoboot, "KEY_PATH", tmp_path / "device-key.pem")
    monkeypatch.setattr(photoboot, "IDENTITY_PATH", tmp_path / "device.json")
    return tmp_path


def test_la_cadena_canonica_coincide_con_el_servidor():
    body = b"{}"
    assert photoboot.canonical_string("POST", "/v1/sketches", "1730000000", "nonce-value-123456", photoboot.sha256_hex(body)) == (
        "POST\n/v1/sketches\n1730000000\nnonce-value-123456\n" + photoboot.sha256_hex(body)
    )
    assert photoboot.sha256_hex(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_la_llave_queda_solo_para_el_dueno(device_dir):
    photoboot.public_key_pem()
    mode = stat.S_IMODE(photoboot.KEY_PATH.stat().st_mode)
    assert mode == 0o600
    pem = photoboot.KEY_PATH.read_text(encoding="utf-8")
    assert "BEGIN PRIVATE KEY" in pem


def test_el_registro_no_guarda_la_contrasena(device_dir, monkeypatch):
    captured = {}

    def fake_open(method, path, body, sign, timeout_s=20):
        captured["method"] = method
        captured["path"] = path
        captured["sign"] = sign
        captured["body"] = json.loads(body.decode("utf-8"))
        return {"deviceId": "dev_cabin", "name": "totem"}

    monkeypatch.setattr(photoboot, "_open", fake_open)
    device_id = photoboot.enroll("booth-pass#1")
    assert device_id == "dev_cabin"
    assert captured["path"] == "/v1/devices/enroll"
    assert captured["sign"] is False
    assert captured["body"]["password"] == "booth-pass#1"
    assert "BEGIN PUBLIC KEY" in captured["body"]["publicKeyPem"]
    saved = photoboot.IDENTITY_PATH.read_text(encoding="utf-8")
    assert "booth-pass#1" not in saved
    assert "dev_cabin" in saved
    assert photoboot.enrolled()


def test_la_firma_verifica_con_la_llave_publica(device_dir):
    photoboot._write_identity({"baseUrl": photoboot.DEFAULT_BASE_URL, "deviceId": "dev_cabin"})
    body = b'{"modelId":"m"}'
    headers = photoboot.sign_headers("POST", "/v1/sketches", body, timestamp="1730000000", nonce="nonce-value-123456")
    public = serialization.load_pem_public_key(photoboot.public_key_pem().encode("ascii"))
    payload = photoboot.canonical_string(
        "POST",
        "/v1/sketches",
        "1730000000",
        "nonce-value-123456",
        photoboot.sha256_hex(body),
    ).encode("utf-8")
    public.verify(__import__("base64").b64decode(headers["X-Signature"]), payload, ec.ECDSA(hashes.SHA256()))
    assert headers["X-Device-Id"] == "dev_cabin"


def test_el_boceto_manda_el_prompt_de_la_cabina(device_dir, monkeypatch):
    photoboot._write_identity({"baseUrl": "https://example.test", "deviceId": "dev_cabin"})
    photoboot.public_key_pem()
    seen = {}

    def fake_open(method, path, body, sign, timeout_s=20):
        seen["path"] = path
        seen["sign"] = sign
        seen["body"] = json.loads(body.decode("utf-8"))
        seen["timeout"] = timeout_s
        return {"modelId": "google/gemini-test", "imageBase64": "aGVsbG8=", "costUsd": 0.04}

    monkeypatch.setattr(photoboot, "_open", fake_open)
    png, meta = photoboot.sketch("google/gemini-test", "ink lines", b"jpeg-bytes", 100)
    assert png == b"hello"
    assert seen["path"] == "/v1/sketches"
    assert seen["sign"] is True
    assert seen["body"]["prompt"] == "ink lines"
    assert seen["body"]["modelId"] == "google/gemini-test"
    assert meta["cost_usd"] == 0.04
    assert Path(photoboot.IDENTITY_PATH).read_text(encoding="utf-8").find("ink lines") == -1

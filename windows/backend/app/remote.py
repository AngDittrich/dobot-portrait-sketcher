"""Control desde el celular: solo si la cabina se abrió con `--red`.

Sin esa opción nada de esto actúa y la cabina atiende a la misma PC, como
siempre. Con ella, lo que llega de otro equipo pasa por aquí:

- solo desde una red privada, y todo pide PIN;
- el PIN es nuevo cada vez que se abre y no es el del panel;
- no se aceptan movimientos que sigan solos hasta recibir un alto, porque el
  alto puede no llegar si se cae el Wi-Fi;
- mientras un equipo mueve el brazo, otro no puede. El paro siempre entra.
"""

from __future__ import annotations

import hmac
import ipaddress
import os
import secrets
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.admin_ops import issue_token, token_ok

FLAG = "CABINA_RED"
PIN = "CABINA_PIN_CELULAR"

TRIES = 5
LOCK_S = 60.0
# Cuánto conserva el mando quien movió el brazo por última vez.
LEASE_S = 15.0

# Siguen hasta que llega otra orden: `jog` es MoveJog y `pad` encadena pasos largos.
UNTIL_STOPPED = {"jog", "pad"}
# Parar o leer nunca espera turno.
ALWAYS = {"estop", "pause", "stop", "holdstop", "padstop", "di", "tooldi", "inverse"}
# Un `<img>` no puede mandar cabeceras: estas rutas revisan el token de la dirección.
IMAGE_ROUTES = ("/api/admin/archive/", "/api/admin/sketches/")

_phones: set[str] = set()
_failed = 0
_locked_until = 0.0
_owner = ""
_owner_at = 0.0
_running: dict[str, int] = {}


def enabled() -> bool:
    return os.environ.get(FLAG) == "1"


def new_pin() -> str:
    return f"{secrets.randbelow(10_000):04d}"


def reset() -> None:
    global _failed, _locked_until, _owner, _owner_at
    _phones.clear()
    _running.clear()
    _failed, _locked_until, _owner, _owner_at = 0, 0.0, "", 0.0


def _address(host: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        address = ipaddress.ip_address((host or "").split("%")[0])
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def is_remote(request: Request) -> bool:
    if not enabled():
        return False
    address = _address(request.client.host if request.client else None)
    return address is None or not address.is_loopback


def unlock(pin: str) -> str:
    """Token para un celular. Cinco PIN malos seguidos cierran la entrada un minuto."""
    global _failed, _locked_until
    now = time.monotonic()
    if now < _locked_until:
        raise HTTPException(status_code=429, detail=f"Demasiados intentos. Espera {int(_locked_until - now) + 1} s.")
    expected = os.environ.get(PIN, "")
    if len(expected) != 4 or not hmac.compare_digest(pin.encode(), expected.encode()):
        _failed += 1
        if _failed >= TRIES:
            _failed = 0
            _locked_until = now + LOCK_S
        raise HTTPException(status_code=401, detail="pin incorrecto")
    _failed = 0
    token = issue_token()
    _phones.add(token)
    return token


def claim(token: str | None, action: str = "", *, moving: bool = True) -> None:
    """Pide el mando antes de mover. 409 si lo tiene otro equipo."""
    global _owner, _owner_at
    if not enabled() or action in ALWAYS or (action == "jog" and not moving):
        return
    token = token or ""
    if token in _phones and action in UNTIL_STOPPED:
        raise HTTPException(status_code=409, detail="Desde el celular el brazo se mueve con Continuo o por pasos.")
    now = time.monotonic()
    if _owner and _owner != token and (_running.get(_owner) or now - _owner_at < LEASE_S):
        raise HTTPException(
            status_code=409, detail="Otro equipo está moviendo el robot. Espera a que termine e intenta de nuevo."
        )
    _owner, _owner_at = token, now


def _refuse(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status)


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        global _owner_at
        if not enabled():
            return await call_next(request)
        path = request.url.path
        token = request.headers.get("x-admin-token", "")
        if is_remote(request):
            address = _address(request.client.host if request.client else None)
            if address is None or not address.is_private:
                return _refuse(403, "Solo se puede entrar desde la red local.")
            is_api = path == "/api" or path.startswith("/api/")
            is_open = path in {"/api/health", "/api/admin/unlock"} or request.method == "OPTIONS"
            if is_api and not is_open:
                sent = token
                if not sent and request.method == "GET" and path.startswith(IMAGE_ROUTES):
                    sent = request.query_params.get("token", "")
                if not token_ok(sent):
                    return _refuse(401, "hace falta el pin")
        if request.method == "GET" or not token:
            return await call_next(request)
        # Un viaje largo conserva el mando hasta que termina.
        _running[token] = _running.get(token, 0) + 1
        try:
            return await call_next(request)
        finally:
            _running[token] -= 1
            if not _running[token]:
                del _running[token]
            if token == _owner:
                _owner_at = time.monotonic()

"""El registro del servidor pide el token del panel y no devuelve la contraseña."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import main  # noqa: E402
from app import photoboot  # noqa: E402
from app.admin_ops import drop_tokens, issue_token  # noqa: E402


def _token() -> str:
    drop_tokens()
    return issue_token()


def test_el_estado_del_servidor_pide_token():
    with pytest.raises(main.HTTPException) as excinfo:
        main.admin_server(x_admin_token=None)
    assert excinfo.value.status_code == 401


def test_el_registro_pide_token():
    with pytest.raises(main.HTTPException) as excinfo:
        main.admin_server_enroll(main.ServerEnrollRequest(password="booth-pass#1"), x_admin_token=None)
    assert excinfo.value.status_code == 401


def test_el_estado_no_incluye_contrasena(tmp_path, monkeypatch):
    monkeypatch.setattr(photoboot, "DATA_DIR", tmp_path)
    monkeypatch.setattr(photoboot, "KEY_PATH", tmp_path / "device-key.pem")
    monkeypatch.setattr(photoboot, "IDENTITY_PATH", tmp_path / "device.json")
    data = main.admin_server(x_admin_token=_token())
    assert set(data) == {"base_url", "device_id", "enrolled"}
    assert data["enrolled"] is False

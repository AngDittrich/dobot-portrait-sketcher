"""Volver a dibujar un retrato guardado no consulta a la IA."""

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import archive, main, photoboot
from app.imaging import encode_data_url
from app.pipeline import providers

AJUSTES = providers.Settings("openrouter", "principal", "respaldo", 5.0)
FOTO = cv2.resize(np.random.default_rng(3).integers(0, 255, (8, 6, 3), np.uint8), (300, 400))


def _par() -> bytes:
    hoja = np.full((848, 1264, 3), 255, np.uint8)
    cv2.ellipse(hoja, (310, 400), (250, 300), 0, 0, 360, (0, 0, 0), 5)
    cv2.ellipse(hoja, (950, 400), (200, 280), 0, 0, 360, (0, 0, 0), 5)
    return cv2.imencode(".png", hoja)[1].tobytes()


@pytest.fixture
def cabina(tmp_path, monkeypatch):
    pedidos: list[str] = []

    def pedir(_ajustes, modelo, _referencia, _prompt):
        pedidos.append(modelo)
        return _par(), {"provider": "openrouter", "model": modelo, "seconds": 1}

    monkeypatch.setattr(archive, "ARCHIVE_DIR", tmp_path)
    monkeypatch.setattr(providers, "_request_image", pedir)
    monkeypatch.setattr(providers, "load_settings", lambda: AJUSTES)
    monkeypatch.setattr(photoboot, "enrolled", lambda: True)
    monkeypatch.setattr(main, "_require_admin", lambda _token: None)
    return TestClient(main.app), pedidos, tmp_path


def _pide(api: TestClient, **extra) -> dict:
    reply = api.post("/api/sketch", json={"image": encode_data_url(FOTO), **extra})
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_la_misma_foto_no_se_paga_dos_veces(cabina) -> None:
    api, pedidos, carpeta = cabina
    primero = _pide(api, reuse=True)
    segundo = _pide(api, reuse=True)
    assert len(pedidos) == 1
    assert segundo["segments"] == primero["segments"]
    assert segundo["others"]["anime"]["segments"] == primero["others"]["anime"]["segments"]
    assert segundo["stats"]["ai"]["reused"]
    assert len(list(carpeta.iterdir())) == 2


def test_la_copia_del_archivo_es_la_misma_foto(cabina) -> None:
    api, pedidos, carpeta = cabina
    _pide(api, reuse=True)
    copia = cv2.imread(str(next(carpeta.glob("*/01-original.jpg"))))
    api.post("/api/sketch", json={"image": encode_data_url(copia), "reuse": True})
    assert len(pedidos) == 1


def test_un_dibujo_en_jpeg_tambien_se_repite(cabina, monkeypatch) -> None:
    api, _, _ = cabina
    hoja = cv2.imdecode(np.frombuffer(_par(), np.uint8), cv2.IMREAD_COLOR)
    jpeg = cv2.imencode(".jpg", hoja)[1].tobytes()
    monkeypatch.setattr(providers, "_request_image", lambda *_: (jpeg, {"provider": "openrouter", "seconds": 1}))
    _pide(api)
    assert len(api.get("/api/admin/drawings").json()["drawings"]) == 1
    assert _pide(api, reuse=True)["stats"]["ai"]["reused"]


def test_sin_pedirlo_o_con_rasgos_si_consulta(cabina) -> None:
    api, pedidos, _ = cabina
    _pide(api)
    _pide(api)
    _pide(api, reuse=True, traits=["chef"])
    assert len(pedidos) == 3


def test_otra_foto_si_consulta(cabina) -> None:
    api, pedidos, _ = cabina
    _pide(api, reuse=True)
    api.post("/api/sketch", json={"image": encode_data_url(255 - FOTO), "reuse": True})
    assert len(pedidos) == 2


def test_la_lista_junta_los_dos_estilos_y_se_puede_dibujar(cabina) -> None:
    api, pedidos, _ = cabina
    primero = _pide(api)
    lista = api.get("/api/admin/drawings").json()["drawings"]
    assert len(lista) == 1
    reply = api.post(f"/api/admin/archive/{lista[0]['folder']}/sketch")
    assert reply.status_code == 200
    assert reply.json()["segments"] == primero["segments"]
    assert main.sketches.get(reply.json()["id"]) is not None
    assert len(pedidos) == 1


@pytest.mark.parametrize("folder", ["nada", "20261228_104345_sk_0000000000", "..%2F.."])
def test_una_carpeta_que_no_existe_se_rechaza(cabina, folder: str) -> None:
    assert cabina[0].post(f"/api/admin/archive/{folder}/sketch").status_code in {404, 405, 409}

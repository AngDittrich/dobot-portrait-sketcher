"""Retrato y Anime salen de una sola consulta: una imagen que se corta en dos."""

import os
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import main, photoboot  # noqa: E402
from app.pipeline import providers  # noqa: E402

ANCHO, ALTO = 1264, 848
AJUSTES = providers.Settings("openrouter", "principal", "respaldo", 5.0)
FOTO = np.full((400, 300, 3), 200, np.uint8)


def _hoja(izquierda: tuple[int, int], derecha: tuple[int, int]) -> np.ndarray:
    """Un óvalo por dibujo; cada par es de qué x a qué x va."""
    hoja = np.full((ALTO, ANCHO, 3), 255, np.uint8)
    for x0, x1 in (izquierda, derecha):
        cv2.ellipse(hoja, ((x0 + x1) // 2, 400), ((x1 - x0) // 2, 300), 0, 0, 360, (0, 0, 0), 5)
    return hoja


def _png(hoja: np.ndarray) -> bytes:
    return cv2.imencode(".png", hoja)[1].tobytes()


def _tinta(panel: np.ndarray) -> np.ndarray:
    return np.flatnonzero((panel[:, :, 0] < 128).any(axis=0))


def _toca_el_corte(izquierdo: np.ndarray, derecho: np.ndarray) -> bool:
    return bool(_tinta(izquierdo).max() >= izquierdo.shape[1] - 3 or _tinta(derecho).min() <= 2)


@pytest.mark.parametrize(
    ("izquierda", "derecha"),
    [((60, 560), (700, 1200)), ((60, 690), (760, 1200)), ((60, 500), (570, 1200))],
    ids=["centrados", "corrido a la derecha", "corrido a la izquierda"],
)
def test_corta_por_el_hueco_y_no_por_la_mitad(izquierda, derecha) -> None:
    uno, otro = providers.split_pair(_png(_hoja(izquierda, derecha)))
    escala = providers.PANEL_HEIGHT / ALTO
    assert uno.shape[0] == otro.shape[0] == providers.PANEL_HEIGHT
    assert not _toca_el_corte(uno, otro)
    assert np.ptp(_tinta(uno)) == pytest.approx((izquierda[1] - izquierda[0]) * escala, abs=12)
    assert np.ptp(_tinta(otro)) == pytest.approx((derecha[1] - derecha[0]) * escala, abs=12)


def test_la_raya_divisoria_no_llega_al_robot() -> None:
    hoja = _hoja((60, 560), (700, 1200))
    cv2.line(hoja, (632, 0), (632, ALTO), (0, 0, 0), 4)
    assert not _toca_el_corte(*providers.split_pair(_png(hoja)))


def test_si_los_hombros_se_tocan_corta_donde_hay_menos_tinta() -> None:
    hoja = _hoja((60, 560), (700, 1200))
    cv2.line(hoja, (560, 400), (700, 400), (0, 0, 0), 5)
    uno, otro = providers.split_pair(_png(hoja))
    assert abs(uno.shape[1] - otro.shape[1]) < 30


def test_un_solo_dibujo_no_se_da_por_bueno() -> None:
    hoja = np.full((ALTO, ANCHO, 3), 255, np.uint8)
    cv2.rectangle(hoja, (60, 100), (400, 700), (0, 0, 0), 5)
    with pytest.raises(providers.SketchProviderError, match="los dos dibujos"):
        providers.split_pair(_png(hoja))


def test_dos_estilos_con_una_sola_consulta(monkeypatch) -> None:
    pedidos = []

    def pedir(_ajustes, modelo, _referencia, prompt):
        pedidos.append((modelo, prompt))
        return _png(_hoja((60, 560), (700, 1200))), {"provider": "openrouter", "model": modelo, "seconds": 1}

    monkeypatch.setattr(providers, "_request_image", pedir)
    monkeypatch.setattr(providers, "load_settings", lambda: AJUSTES)
    monkeypatch.setattr(photoboot, "enrolled", lambda: True)
    monkeypatch.setitem(main.ai_health, "problem", "de antes")
    bocetos = main.build_photo_sketches(FOTO, main.SketchParams(), ["chef"])
    assert list(bocetos) == ["retrato", "anime"]
    assert len(pedidos) == 1
    assert main.ai_health["problem"] == ""
    assert "plain toque" in pedidos[0][1]
    assert [boceto["stats"]["ai"]["style"] for boceto in bocetos.values()] == ["retrato", "anime"]


def test_sin_clave_queda_solo_el_de_respaldo(monkeypatch) -> None:
    razones = []

    def respaldo(_imagen, _params, drawing=None, fallback_reason=None):
        razones.append((drawing, fallback_reason))
        return {}

    monkeypatch.setattr(photoboot, "enrolled", lambda: False)
    monkeypatch.setattr(providers, "load_settings", lambda: providers.Settings("auto", "a", "b", 5.0))
    monkeypatch.setattr(main, "build_sketch", respaldo)
    monkeypatch.setitem(main.ai_health, "problem", "")
    assert list(main.build_photo_sketches(FOTO, main.SketchParams())) == ["retrato"]
    assert razones[0][0] is None and "ningún proveedor" in razones[0][1]
    # El panel avisa al operador con esto, hasta que un retrato salga con IA.
    assert "ningún proveedor" in main.ai_health["problem"]


def test_si_se_tocan_no_corta_dentro_de_una_persona() -> None:
    # Con bata, el hombro cruza la mitad y el hueco más limpio queda en la manga.
    hoja = np.full((ALTO, ANCHO, 3), 255, np.uint8)
    for x0, x1 in ((40, 480), (780, 1220)):
        cv2.ellipse(hoja, ((x0 + x1) // 2, 300), ((x1 - x0) // 2, 200), 0, 0, 360, (0, 0, 0), 5)
    cv2.line(hoja, (260, 600), (1000, 600), (0, 0, 0), 5)
    cv2.line(hoja, (600, 600), (600, 800), (0, 0, 0), 5)
    uno, otro = providers.split_pair(_png(hoja))
    assert abs(uno.shape[1] - otro.shape[1]) < 0.04 * (uno.shape[1] + otro.shape[1])

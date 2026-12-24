"""El dibujo de IA subido sale en el marco de la foto y con zoom de retrato."""

import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.main import SketchParams, build_sketch  # noqa: E402
from app.pipeline import framing  # noqa: E402

CARA = (400.0, 250.0, 200.0, 260.0)


@pytest.mark.parametrize("ratio", [0.6, 0.8, 1.0, 16 / 9])
def test_la_ventana_lleva_la_cara_entera_y_la_proporcion_pedida(ratio: float) -> None:
    x0, y0, x1, y1 = framing.portrait_window(1000, 1400, CARA, ratio)
    x, y, ancho, alto = CARA
    assert x0 < x and x1 > x + ancho
    assert 0 <= y0 < y and y + alto < y1 <= 1400
    con_rotulo = (y1 - y0) + framing.CAPTION_BAND * (x1 - x0)
    assert (x1 - x0) / con_rotulo == pytest.approx(ratio, rel=0.01)


def test_en_vertical_acerca_y_no_se_sale_del_dibujo() -> None:
    x0, _, x1, _ = framing.portrait_window(1000, 1400, CARA, 0.8)
    assert x0 >= 0 and x1 <= 1000
    assert x1 - x0 == pytest.approx(CARA[2] * framing.FACE_WIDTHS, abs=1)


def test_un_marco_apaisado_rellena_con_papel(monkeypatch) -> None:
    monkeypatch.setattr(framing, "find_face", lambda *_: CARA)
    recorte = framing.zoom_portrait(np.zeros((1400, 800, 3), np.uint8), None, 3.0)
    assert recorte.shape[1] > 800
    assert recorte[0, 0].tolist() == recorte[0, -1].tolist() == [255, 255, 255]


def test_sin_cara_el_dibujo_entra_completo(monkeypatch) -> None:
    monkeypatch.setattr(framing, "find_face", lambda *_: None)
    imagen = np.full((80, 220, 3), 255, np.uint8)
    imagen[36:44, 30:190] = 0
    con = build_sketch(imagen, SketchParams(), source="ink", frame_ratio=0.8)
    sin = build_sketch(imagen, SketchParams(), source="ink")
    assert con["stats"]["width"] == sin["stats"]["width"]


def test_dos_fotos_a_la_vez_no_entran_juntas_a_los_modelos(monkeypatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from time import sleep

    from app import main

    dentro, juntas = [], []

    def render(imagen, **_):
        dentro.append(1)
        sleep(0.05)
        juntas.append(len(dentro))
        dentro.pop()
        mascara = np.zeros((80, 220), np.uint8)
        mascara[36:44, 30:190] = 255
        return {"mask": mascara, "crop": imagen, "total_ms": 1, "face": None}

    monkeypatch.setattr(main.renderer, "render", render)
    foto = np.full((80, 220, 3), 255, np.uint8)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: build_sketch(foto, SketchParams(use_ai=False)), range(2)))
    assert juntas == [1, 1]


def test_el_ancla_sale_de_los_ojos_y_la_boca(monkeypatch) -> None:
    fila = np.array([100, 80, 200, 260, 150, 180, 250, 180, 200, 220, 160, 280, 240, 280], float)
    monkeypatch.setattr(framing, "_largest_face", lambda *_: fila)
    assert framing.face_anchor(np.zeros((10, 10, 3), np.uint8), None) == (200.0, 230.0, 200.0)


def test_el_boceto_dice_donde_empieza_el_rotulo() -> None:
    imagen = np.full((80, 220, 3), 255, np.uint8)
    imagen[36:44, 30:190] = 0
    con = build_sketch(imagen, SketchParams(), source="ink", caption=True)
    sin = build_sketch(imagen, SketchParams(), source="ink")
    assert con["anchor"] is None
    letras = min(y for trazo in con["strokes"][-5:] for _, y in trazo["points"])
    assert con["strokes"][0]["points"][0][1] < con["caption_top"] < letras
    assert sin["caption_top"] == sin["stats"]["height"]

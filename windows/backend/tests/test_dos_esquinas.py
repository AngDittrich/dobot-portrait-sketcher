"""Calibraciones guardadas con dos esquinas opuestas: se siguen leyendo."""

import math

import pytest

from app.robot.booth import BoothError, parse_booth
from app.robot.frame import Corner, Frame, FrameError, summary
from app.robot.stack import plane_z


def _hoja(ancho: float, alto: float, grados: float = 0.0, x: float = 320.0, y: float = 130.0) -> list[tuple[float, float]]:
    """Las puntas tl, tr, bl, br de una hoja real, girada sobre la superior izquierda."""
    giro = math.radians(-90.0 + grados)
    u = (math.cos(giro), math.sin(giro))
    v = (u[1], -u[0])
    return [
        (x + a * ancho * u[0] + b * alto * v[0], y + a * ancho * u[1] + b * alto * v[1])
        for a, b in ((0, 0), (1, 0), (0, 1), (1, 1))
    ]


def _frame(puntas: list[tuple[float, float]], hoja: str, z: tuple[float, float] = (-65.0, -65.0)) -> Frame:
    tl, _, _, br = puntas
    return Frame.from_diagonal(Corner(*tl, z[0], 0.0), Corner(*br, z[1], 0.0), hoja)


@pytest.mark.parametrize("grados", [0.0, 3.0, -4.0, 90.0, 180.0])
@pytest.mark.parametrize(
    ("hoja", "ancho", "alto"), [("a5", 210, 148), ("carta", 279, 216), ("a4", 297, 210), ("media_carta", 216, 140)]
)
def test_encuentra_las_otras_dos_esquinas(hoja: str, ancho: float, alto: float, grados: float) -> None:
    puntas = _hoja(ancho, alto, grados)
    frame = _frame(puntas, hoja)
    assert (frame.tr.x, frame.tr.y) == pytest.approx(puntas[1])
    assert (frame.bl.x, frame.bl.y) == pytest.approx(puntas[2])
    assert (frame.width, frame.height) == pytest.approx((ancho, alto))
    assert frame.corner_angle_deg == pytest.approx(90.0)


def test_da_lo_mismo_que_con_tres_esquinas() -> None:
    tl, tr, bl, _ = (Corner(*punta, -65.0, 0.0) for punta in _hoja(210, 148, 2.0))
    tres = Frame.from_corners(tl, tr, bl)
    dos = _frame(_hoja(210, 148, 2.0), "a5")
    for u, v in ((0, 0), (105, 74), (210, 148), (30, 120)):
        assert dos.to_robot(u, v) == pytest.approx(tres.to_robot(u, v), abs=1e-6)


def test_la_altura_sigue_la_diagonal() -> None:
    frame = _frame(_hoja(210, 148), "a5", z=(-65.0, -63.0))
    assert frame.named("tl")[2] == pytest.approx(-65.0)
    assert frame.named("br")[2] == pytest.approx(-63.0)
    assert frame.named("center")[2] == pytest.approx(-64.0)
    # Las cuatro quedan en un mismo plano.
    assert frame.tr.z + frame.bl.z == pytest.approx(frame.tl.z + frame.br.z)
    x, y, z, _ = frame.named("center")
    assert plane_z(frame, x, y) == pytest.approx(z)


def test_un_milimetro_de_error_no_tuerce_la_hoja() -> None:
    puntas = _hoja(210, 148)
    puntas[3] = (puntas[3][0] + 1.0, puntas[3][1])
    frame = _frame(puntas, "a5")
    assert abs(frame.tilt_deg) < 0.4
    assert math.dist((frame.tr.x, frame.tr.y), puntas[1]) < 1.1


def test_otro_tamano_se_rechaza() -> None:
    # Una hoja Carta con A4 elegido: 11 mm de diferencia en la diagonal.
    with pytest.raises(FrameError, match="tamaño"):
        _frame(_hoja(279, 216), "a4")
    with pytest.raises(FrameError, match="repetidas"):
        _frame([(300, 0)] * 4, "a5")
    with pytest.raises(FrameError, match="elige"):
        _frame(_hoja(210, 148), "")


def test_avisa_si_la_hoja_sale_girada() -> None:
    derecha = summary(_frame(_hoja(210, 148, 0.5), "a5"))
    assert derecha["tilt_deg"] == pytest.approx(0.5)
    assert derecha["paper"]["label"] == "A5"
    assert derecha["warnings"] == []
    # La hoja parada en vez de acostada.
    parada = summary(_frame(_hoja(148, 210), "a5"))
    assert any("girada" in aviso for aviso in parada["warnings"])


def test_se_guarda_con_dos_esquinas_y_su_tamano() -> None:
    tl, _, _, br = _hoja(210, 148)
    puntas = {k: {"x": p[0], "y": p[1], "z": -65.0, "r": 0.0} for k, p in (("tl", tl), ("br", br))}
    base = {"backend": "mg400", "host": "192.168.1.6", "sheet": "a5", "corners": puntas}
    booth = parse_booth(base)
    assert set(booth.corners) == {"tl", "br", "sheet"}
    assert booth.corners["sheet"] == "a5"
    # Leer lo guardado da la misma hoja.
    assert parse_booth(booth.as_dict()).frame == booth.frame
    with pytest.raises(BoothError, match="tamaño"):
        parse_booth({**base, "sheet": "carta"})


def test_falta_una_esquina() -> None:
    with pytest.raises(FrameError, match="las tres"):
        Frame.from_dict({"tl": {"x": 300, "y": 0, "z": -65}, "sheet": "a5"})


def test_libre_toma_la_medida_de_las_esquinas() -> None:
    frame = _frame([(350.0, 90.0), (0, 0), (0, 0), (230.0, -85.0)], "libre")
    assert (frame.width, frame.height) == pytest.approx((175.0, 120.0))
    assert (frame.tr.x, frame.tr.y, frame.bl.x, frame.bl.y) == pytest.approx((350.0, -85.0, 230.0, 90.0))
    datos = summary(frame)
    assert datos["paper"]["label"] == "Libre"
    assert datos["tilt_deg"] == pytest.approx(0.0)
    assert datos["warnings"] == []


def test_libre_puede_ser_vertical_y_se_guarda() -> None:
    frame = _frame([(400.0, 50.0), (0, 0), (0, 0), (200.0, -50.0)], "libre")
    assert frame.orientation == "vertical"
    assert Frame.from_dict(frame.as_dict()) == frame
    booth = parse_booth({"backend": "mg400", "host": "192.168.1.6", "sheet": "libre", "corners": frame.as_dict()})
    assert booth.sheet == "libre"


@pytest.mark.parametrize("br", [(400.0, 50.0), (230.0, 120.0), (345.0, -85.0)])
def test_libre_rechaza_esquinas_al_reves_o_pegadas(br: tuple[float, float]) -> None:
    with pytest.raises(FrameError, match="Libre"):
        _frame([(350.0, 90.0), (0, 0), (0, 0), br], "libre")

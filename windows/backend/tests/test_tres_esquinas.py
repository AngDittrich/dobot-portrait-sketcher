"""La hoja sale de tres esquinas tocadas, aunque esté girada."""

import math

import pytest

from app.robot.booth import BoothError, parse_booth
from app.robot.frame import Corner, Frame, FrameError, summary
from app.robot.stack import plane_z, same_corners


def _puntas(ancho: float, alto: float, grados: float) -> dict[str, tuple[float, float]]:
    """Una hoja real centrada donde la pone la cabina, girada sobre su centro."""
    giro = math.radians(-90.0 + grados)
    u, v = (math.cos(giro), math.sin(giro)), (math.sin(giro), -math.cos(giro))
    return {
        nombre: tuple(c + a * ancho * p + b * alto * q for c, p, q in zip((-5.5, 330.0), u, v, strict=True))
        for nombre, a, b in (("tl", -0.5, -0.5), ("tr", 0.5, -0.5), ("bl", -0.5, 0.5), ("br", 0.5, 0.5))
    }


def _esquinas(puntas: dict, hoja: str = "libre", **extra) -> dict:
    datos = {k: {"x": puntas[k][0], "y": puntas[k][1], "z": -42.0, "r": 0.0} for k in ("tl", "tr", "bl")}
    return {**datos, "sheet": hoja, **extra}


def _cabina(corners: dict, hoja: str = "libre") -> dict:
    return {"backend": "mg400", "host": "192.168.1.6", "sheet": hoja, "corners": corners}


@pytest.mark.parametrize("grados", [0.0, 5.0, -12.0, 30.0, 90.0])
def test_la_hoja_girada_conserva_su_forma(grados: float) -> None:
    puntas = _puntas(140, 190, grados)
    frame = Frame.from_dict(_esquinas(puntas))
    assert (frame.width, frame.height) == pytest.approx((140, 190))
    for nombre, punta in puntas.items():
        assert frame.named(nombre)[:2] == pytest.approx(punta)
    assert summary(frame)["warnings"] == []


def test_se_guarda_y_se_vuelve_a_leer_igual() -> None:
    puntas = _puntas(140, 190, 8)
    puntas["bl"] = (puntas["bl"][0] + 1.5, puntas["bl"][1])
    booth = parse_booth(_cabina(_esquinas(puntas, br_z=-43.0)))
    assert set(booth.corners) == {"tl", "tr", "bl", "br_z", "sheet"}
    otra = parse_booth(booth.as_dict())
    assert same_corners(booth.frame, otra.frame)
    assert otra.frame.leveled == ("br",)


def test_la_cuarta_altura_sale_del_plano_o_se_mide() -> None:
    corners = _esquinas(_puntas(140, 190, 8))
    corners["tr"]["z"], corners["bl"]["z"] = -43.0, -44.0
    assert Frame.from_dict(corners).named("br")[2] == pytest.approx(-45.0, abs=0.001)
    medida = Frame.from_dict({**corners, "br_z": -44.2})
    x, y, z, _ = medida.named("br")
    assert z == pytest.approx(-44.2)
    assert plane_z(medida, x, y) == pytest.approx(-44.2)
    assert summary(medida)["warnings"] == []
    assert any("tuercen" in aviso for aviso in summary(Frame.from_dict({**corners, "br_z": -40.0}))["warnings"])


def test_en_espejo_no_se_guarda() -> None:
    corners = _esquinas(_puntas(140, 190, 0))
    corners["tr"], corners["bl"] = corners["bl"], corners["tr"]
    with pytest.raises(BoothError, match="espejo"):
        parse_booth(_cabina(corners))


def test_una_esquina_chueca_se_rechaza_y_una_floja_se_avisa() -> None:
    puntas = _puntas(140, 190, 0)
    chueca = _esquinas({**puntas, "tr": (puntas["tr"][0] + 25, puntas["tr"][1])})
    with pytest.raises(FrameError, match="deben ser 90"):
        Frame.from_dict(chueca)
    floja = summary(Frame.from_dict(_esquinas({**puntas, "tr": (puntas["tr"][0] + 10, puntas["tr"][1])})))
    assert abs(floja["raw_angle_deg"] - 90) == pytest.approx(4.1, abs=0.1)
    assert any("descentrado" in aviso for aviso in floja["warnings"])


def test_el_papel_elegido_revisa_la_medida() -> None:
    puntas = _puntas(210, 148, 3)
    assert summary(Frame.from_dict(_esquinas(puntas, "a5")))["warnings"] == []
    avisos = summary(Frame.from_dict(_esquinas(puntas, "media_carta")))["warnings"]
    assert any("Media carta" in aviso for aviso in avisos)


def test_falta_una() -> None:
    corners = _esquinas(_puntas(140, 190, 0))
    del corners["bl"]
    with pytest.raises(FrameError, match="las tres"):
        Frame.from_dict(corners)

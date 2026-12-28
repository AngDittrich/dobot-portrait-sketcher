"""Las cuatro alturas de la hoja, medidas una por una."""

import pytest

from app.robot.booth import parse_booth
from app.robot.frame import Frame, FrameError, summary
from app.robot.stack import Stack, plane_z, retaught, same_corners

HOJA = {
    "tl": {"x": 130.182, "y": 360.487, "z": -15.568, "r": 0.0},
    "br": {"x": 42.508, "y": 264.352, "z": -19.35, "r": 0.0},
    "sheet": "libre",
}


def test_sin_medir_avisa_que_las_esquinas_no_estan_parejas() -> None:
    avisos = summary(Frame.from_dict(HOJA), 5.0)["warnings"]
    assert any("Altura" in aviso for aviso in avisos)


def test_pasa_por_las_cuatro_alturas() -> None:
    frame = Frame.from_dict({**HOJA, "tr_z": -16.0, "bl_z": -18.5})
    alturas = [frame.named(punto)[2] for punto in ("tl", "tr", "bl", "br")]
    assert alturas == pytest.approx([-15.568, -16.0, -18.5, -19.35])
    x, y, z, _ = frame.named("center")
    assert z == pytest.approx(sum(alturas) / 4)
    assert plane_z(frame, x, y) == pytest.approx(z)
    for punto in ("tr", "br", "bl"):
        x, y, z, _ = frame.named(punto)
        assert plane_z(frame, x, y) == pytest.approx(z)


def test_se_guardan_y_se_vuelven_a_leer() -> None:
    corners = {**HOJA, "tr_z": -16.0, "bl_z": -18.5}
    booth = parse_booth({"backend": "mg400", "host": "192.168.1.6", "sheet": "libre", "corners": corners})
    assert booth.corners == corners
    assert Frame.from_dict(booth.corners).leveled == ("tr", "bl")
    assert "tr_z" not in Frame.from_dict(HOJA).as_dict()


def test_una_altura_mal_tomada_se_avisa() -> None:
    avisos = summary(Frame.from_dict({**HOJA, "tr_z": -10.0, "bl_z": -18.5}), 5.0)["warnings"]
    assert any("tuercen" in aviso for aviso in avisos)


@pytest.mark.parametrize("mala", ["x", float("nan"), 5000])
def test_rechaza_alturas_que_no_son_numeros(mala: object) -> None:
    with pytest.raises(FrameError, match="altura"):
        Frame.from_dict({**HOJA, "tr_z": mala, "bl_z": -18.0})


def test_cambiar_solo_la_ultima_esquina_cuenta_como_otra_hoja() -> None:
    antes = Frame.from_dict({**HOJA, "tr_z": -16.0, "bl_z": -18.5})
    despues = Frame.from_dict({**HOJA, "br": {**HOJA["br"], "z": -19.0}, "tr_z": -16.0, "bl_z": -18.5})
    assert not same_corners(antes, despues)


def test_medir_con_la_pila_gastada_cuenta_desde_hoy() -> None:
    antes = Frame.from_dict({**HOJA, "tr_z": -16.0, "bl_z": -18.5})
    pila = Stack(taught=100, left=50, sheet_mm=0.1)
    baja = {k: {**HOJA[k], "z": HOJA[k]["z"] - 5.0} for k in ("tl", "br")}
    hoy = Frame.from_dict({**baja, "sheet": "libre", "tr_z": -21.2, "bl_z": -23.5})
    assert retaught(pila, antes, hoy).drop_mm == pytest.approx(0.0)


def test_con_una_sola_medida_la_otra_se_sigue_calculando() -> None:
    frame = Frame.from_dict({**HOJA, "tr_z": -16.0})
    assert frame.tr.z == -16.0
    assert frame.bl.z == pytest.approx(Frame.from_dict(HOJA).bl.z)
    assert frame.as_dict() == {**HOJA, "tr_z": -16.0}

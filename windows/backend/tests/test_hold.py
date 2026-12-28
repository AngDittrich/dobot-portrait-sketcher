"""Modo Continuo de Calibración: avanza mientras se mantiene apretado y se queda al soltar."""

import asyncio
import math
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import main  # noqa: E402
from app.admin_ops import drop_tokens, issue_token  # noqa: E402
from app.robot import busy, client as client_ops  # noqa: E402
from app.robot.client import (  # noqa: E402
    HOLD_LOWER_MAX,
    HOLD_SPEED_MAX,
    HOLD_STEP_S,
    MG400Client,
)
from app.robot.frame import REACH_MAX_MM  # noqa: E402
from app.robot.mg400 import MG400Error, Reply  # noqa: E402

MOVL = re.compile(r"MovL\(([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+),")


class Enlace:
    """El brazo llega al instante, salvo que esté trabado."""

    def __init__(self, x: float = 300.0, y: float = 0.0, z: float = -60.0) -> None:
        self.moves: list[str] = []
        self.dashboards: list[str] = []
        self.trabado = False
        self.codigo = 0
        self.pose_value = (x, y, z, math.degrees(math.atan2(y, x)) - 50.0)

    def move(self, command: str) -> Reply:
        self.moves.append(command)
        found = MOVL.search(command)
        if found and not self.trabado and self.codigo == 0:
            self.pose_value = tuple(float(part) for part in found.groups())  # type: ignore[assignment]
        return Reply(code=self.codigo, value="")

    def dashboard(self, command: str) -> Reply:
        self.dashboards.append(command)
        return Reply(code=0, value="")

    def prepare(self, _percent: int = 20) -> None:
        return None

    def pose(self) -> tuple[float, float, float, float]:
        return self.pose_value

    def angles(self) -> tuple[float, float, float, float]:
        j1 = math.degrees(math.atan2(self.pose_value[1], self.pose_value[0]))
        return (j1, 10.0, 30.0, self.pose_value[3] - j1)

    def errors(self) -> str:
        return ""


def _cliente(enlace: Enlace) -> MG400Client:
    return MG400Client(link=enlace, z_draw=-167.0, z_travel=-160.0, r=0.0, origin_x=300.0, origin_y=0.0)


def _tramos(cliente: MG400Client, axis: str, speed: float, veces: int, gesto: int = 1) -> None:
    async def correr() -> None:
        for _ in range(veces):
            await cliente.hold_step(axis, speed, gesto)

    asyncio.run(correr())


def test_avanza_en_tramos_cortos_mientras_se_mantiene() -> None:
    enlace = Enlace()
    _tramos(_cliente(enlace), "X+", 10, 4)
    assert len(enlace.moves) == 4
    assert enlace.pose_value[0] == pytest.approx(300.0 + 4 * 10 * HOLD_STEP_S)
    assert enlace.pose_value[1:3] == pytest.approx((0.0, -60.0), abs=0.01)


def test_x_y_conservan_la_muneca() -> None:
    enlace = Enlace(300.0, 100.0)
    _tramos(_cliente(enlace), "Y-", 20, 5)
    assert enlace.angles()[3] == pytest.approx(-50.0, abs=0.01)


def test_soltar_no_deja_pasar_ordenes_atrasadas() -> None:
    enlace = Enlace()
    cliente = _cliente(enlace)

    async def correr() -> None:
        await cliente.hold_step("X+", 10, 1)
        await cliente.hold_stop(1)
        assert await cliente.hold_step("X+", 10, 1) is None

    asyncio.run(correr())
    assert len(enlace.moves) == 1


def test_volver_a_apretar_si_mueve() -> None:
    enlace = Enlace()
    cliente = _cliente(enlace)
    asyncio.run(cliente.hold_stop(1))
    _tramos(cliente, "X+", 10, 1, gesto=2)
    assert len(enlace.moves) == 1


def test_no_encola_si_el_brazo_no_avanza(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_ops, "HOLD_STUCK_S", 0.1)
    enlace = Enlace()
    enlace.trabado = True
    with pytest.raises(MG400Error, match="dejó de avanzar"):
        _tramos(_cliente(enlace), "X+", 20, 5)
    assert len(enlace.moves) == 1


def test_la_velocidad_tiene_tope_y_bajar_va_mas_lento() -> None:
    enlace = Enlace()
    _tramos(_cliente(enlace), "Z+", 500, 1)
    assert enlace.pose_value[2] == pytest.approx(-60.0 + HOLD_SPEED_MAX * HOLD_STEP_S)
    enlace = Enlace()
    _tramos(_cliente(enlace), "Z-", 20, 1)
    assert enlace.pose_value[2] == pytest.approx(-60.0 - HOLD_LOWER_MAX * HOLD_STEP_S)


def test_se_queda_en_el_borde_del_alcance_y_puede_volver() -> None:
    enlace = Enlace(REACH_MAX_MM - 1.5)
    cliente = _cliente(enlace)
    _tramos(cliente, "X+", 20, 4)
    assert enlace.pose_value[0] <= REACH_MAX_MM + 0.01
    _tramos(cliente, "X-", 20, 2, gesto=2)
    assert enlace.pose_value[0] < REACH_MAX_MM - 3
    # Con la punta ya fuera del anillo solo se admite regresar.
    fuera = Enlace(REACH_MAX_MM + 5)
    _tramos(_cliente(fuera), "X-", 20, 1)
    assert fuera.pose_value[0] < REACH_MAX_MM + 5


def test_api(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    enlace = Enlace()
    monkeypatch.setattr(main, "robot", _cliente(enlace))
    drop_tokens()
    headers = {"X-Admin-Token": issue_token()}
    web = TestClient(main.app)

    def mandar(**body: object):
        return web.post("/api/admin/command", json=body, headers=headers)

    assert mandar(action="hold", axis="X+", speed=10, gesture=1).status_code == 200
    assert mandar(action="holdstop", gesture=1).status_code == 200
    assert mandar(action="hold", axis="X+", speed=10, gesture=1).json()["command"] == ""
    assert mandar(action="hold", axis="J4+", speed=10, gesture=2).status_code == 409
    assert mandar(action="hold", axis="X+", speed=10).status_code == 409
    assert len(enlace.moves) == 1
    monkeypatch.setattr(busy, "active", lambda: True)
    assert mandar(action="hold", axis="X+", speed=10, gesture=3).status_code == 409
    assert len(enlace.moves) == 1

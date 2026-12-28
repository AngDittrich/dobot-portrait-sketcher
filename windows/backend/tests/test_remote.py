"""Control desde el celular: quién entra, qué puede mover y qué pasa si hay dos."""

import pytest
from fastapi.testclient import TestClient

from app import main, remote
from app.admin_ops import drop_tokens, issue_token
from app.robot import busy

PIN = "4821"


class Robot:
    name = "mg400"
    frame = None

    def __init__(self) -> None:
        self.sent: list[str] = []

    async def hold_step(self, axis: str, _speed: float, _gesture: int) -> str:
        self.sent.append(axis)
        return "MovL()"

    async def hold_stop(self, _gesture: int) -> None:
        self.sent.append("alto")

    async def ask(self, command: str, move: bool = False) -> tuple[int, str]:
        self.sent.append(command)
        return 0, ""


@pytest.fixture
def robot(monkeypatch):
    fake = Robot()
    monkeypatch.setattr(main, "robot", fake)
    monkeypatch.setenv(remote.FLAG, "1")
    monkeypatch.setenv(remote.PIN, PIN)
    monkeypatch.setenv("ADMIN_PIN", "2026")
    monkeypatch.setattr(busy, "_depth", 0)
    remote.reset()
    drop_tokens()
    yield fake
    remote.reset()
    drop_tokens()


def equipo(ip: str) -> TestClient:
    return TestClient(main.app, client=(ip, 50000))


def entrar(ip: str = "192.168.0.40") -> TestClient:
    web = equipo(ip)
    reply = web.post("/api/admin/unlock", json={"pin": PIN})
    assert reply.status_code == 200
    web.headers["X-Admin-Token"] = reply.json()["token"]
    return web


def mover(web: TestClient, **body):
    return web.post("/api/admin/command", json=body)


def test_sin_pin_no_se_puede_nada(robot) -> None:
    web = equipo("192.168.0.40")
    assert web.get("/api/health").status_code == 200
    for method, path in (("post", "/api/jobs"), ("post", "/api/jobs/cancel"), ("post", "/api/sketch"), ("get", "/api/admin/status")):
        assert getattr(web, method)(path).status_code == 401
    assert web.get("/api/admin/archive/x/y.png?token=malo").status_code == 401
    assert mover(web, action="estop").status_code == 401
    assert robot.sent == []


def test_internet_no_entra(robot) -> None:
    assert equipo("8.8.8.8").get("/api/health").status_code == 403


def test_el_pin_del_panel_no_sirve_en_el_celular(robot) -> None:
    assert equipo("192.168.0.40").post("/api/admin/unlock", json={"pin": "2026"}).status_code == 401
    # La PC conserva el suyo.
    assert equipo("127.0.0.1").post("/api/admin/unlock", json={"pin": "2026"}).status_code == 200


def test_cinco_intentos_y_espera(robot, monkeypatch) -> None:
    web = equipo("192.168.0.40")
    for _ in range(remote.TRIES):
        assert web.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 401
    # Ni con el bueno, ni desde otro celular.
    assert equipo("192.168.0.41").post("/api/admin/unlock", json={"pin": PIN}).status_code == 429
    monkeypatch.setattr(remote, "_locked_until", 0.0)
    assert web.post("/api/admin/unlock", json={"pin": PIN}).status_code == 200


def test_desde_el_celular_no_hay_movimientos_sin_fin(robot) -> None:
    web = entrar()
    assert mover(web, action="jog", axis="X+").status_code == 409
    assert mover(web, action="pad", x=1).status_code == 409
    assert robot.sent == []
    assert mover(web, action="hold", axis="X+", speed=5, gesture=1).status_code == 200
    assert mover(web, action="holdstop", gesture=1).status_code == 200
    assert robot.sent == ["X+", "alto"]


def test_uno_mueve_y_el_otro_espera(robot, monkeypatch) -> None:
    uno, otro = entrar("192.168.0.40"), entrar("192.168.0.41")
    assert mover(uno, action="hold", axis="X+", speed=5, gesture=1).status_code == 200
    assert mover(otro, action="hold", axis="X-", speed=5, gesture=2).status_code == 409
    assert otro.post("/api/admin/goto", json={}).status_code == 409
    assert otro.post("/api/admin/settings", json={}).status_code == 409
    # La PC también espera, pero parar siempre entra.
    pc = equipo("127.0.0.1")
    pc.headers["X-Admin-Token"] = issue_token()
    assert mover(pc, action="enable").status_code == 409
    assert mover(otro, action="estop").status_code == 200
    assert robot.sent[-1] == "EmergencyStop()"
    monkeypatch.setattr(remote, "LEASE_S", 0.0)
    assert mover(otro, action="hold", axis="X-", speed=5, gesture=3).status_code == 200


def test_un_viaje_largo_conserva_el_mando(robot, monkeypatch) -> None:
    monkeypatch.setattr(remote, "LEASE_S", 0.0)
    remote.claim("a")
    remote._running["a"] = 1
    with pytest.raises(main.HTTPException):
        remote.claim("b")
    del remote._running["a"]
    remote.claim("b")


def test_apagado_no_cambia_nada(robot, monkeypatch) -> None:
    monkeypatch.delenv(remote.FLAG)
    web = equipo("127.0.0.1")
    web.headers["X-Admin-Token"] = issue_token()
    otro = equipo("127.0.0.1")
    otro.headers["X-Admin-Token"] = issue_token()
    assert mover(web, action="hold", axis="X+", speed=5, gesture=1).status_code == 200
    assert mover(otro, action="hold", axis="X-", speed=5, gesture=2).status_code == 200
    assert web.post("/api/jobs/cancel").json() == {"cancelled": False}

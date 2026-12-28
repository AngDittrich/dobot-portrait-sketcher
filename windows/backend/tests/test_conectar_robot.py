"""Arranque con el robot real: la IP, la revisión del enlace y qué se guarda."""

import json

import pytest

from app.robot import booth as booth_ops
from app.robot.mg400 import MG400Error
from tools import conectar_robot


class FakeLink:
    def __init__(self, mode=5, error=None):
        self._mode, self._error, self.closed = mode, error, False

    def mode(self):
        if self._error:
            raise self._error
        return self._mode

    def pose(self):
        return 300.0, 0.0, 50.0, 0.0

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def own_file(monkeypatch, tmp_path):
    monkeypatch.delenv("ROBOT_SIMULADO", raising=False)
    monkeypatch.setattr(booth_ops, "PATH", tmp_path / "robot.json")


def saved():
    return json.loads(booth_ops.PATH.read_text(encoding="utf-8"))


def test_only_ipv4_is_accepted():
    assert conectar_robot.clean_host(" 192.168.1.6 ") == "192.168.1.6"
    for bad in ("", "192.168.1", "robot", "192.168.1.600"):
        assert conectar_robot.clean_host(bad) is None


def test_check_reads_and_lets_go():
    link = FakeLink()
    assert conectar_robot.check("192.168.1.6", lambda *_a, **_k: link).ok
    assert link.closed


def test_check_explains_the_wrong_mode_and_a_busy_robot():
    wrong = conectar_robot.check("192.168.1.6", lambda *_a, **_k: FakeLink(error=MG400Error("RobotMode devolvio -1")))
    assert not wrong.ok and "TCP/IP" in " ".join(wrong.lines)
    busy = conectar_robot.check("192.168.1.6", lambda *_a, **_k: FakeLink(error=ConnectionError("cerrado")))
    assert not busy.ok and "DobotStudio" in " ".join(busy.lines)


def test_first_time_saves_the_ip_and_asks_for_corners():
    assert conectar_robot.remember("192.168.1.9") is False
    assert saved()["host"] == "192.168.1.9"
    assert saved()["backend"] == "mg400" and saved()["dry_run"] is False
    assert conectar_robot.saved_host() == "192.168.1.9"


def test_a_new_ip_keeps_the_calibration():
    corners = {
        "tl": {"x": 400, "y": 100, "z": -95, "r": 0},
        "tr": {"x": 400, "y": -110, "z": -95, "r": 0},
        "bl": {"x": 252, "y": 100, "z": -95, "r": 0},
    }
    booth_ops.write_booth(
        booth_ops.parse_booth({"backend": "mock", "host": "192.168.1.6", "speed_factor": 35, "corners": corners})
    )
    assert conectar_robot.remember("192.168.2.6") is True
    assert saved()["host"] == "192.168.2.6" and saved()["speed_factor"] == 35
    assert saved()["corners"]["tl"]["x"] == 400


def test_practice_never_reaches_the_real_calibration(monkeypatch):
    monkeypatch.setenv("ROBOT_SIMULADO", "1")
    booth_ops.write_booth(booth_ops.parse_booth({"backend": "mock", "host": "192.168.1.6"}))
    assert not booth_ops.PATH.exists()
    assert booth_ops.load_booth()["backend"] == "mock"
    monkeypatch.delenv("ROBOT_SIMULADO")
    assert booth_ops.load_booth() is None

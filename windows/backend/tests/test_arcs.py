"""Las curvas viajan como `Arc`: menos órdenes y el mismo dibujo en el papel."""

import asyncio
import math
import re
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.pipeline import vectorize as vectorize_ops  # noqa: E402
from app.pipeline.arcs import arc_length, fit_stroke, sample  # noqa: E402
from app.pipeline.caption import append_caption  # noqa: E402
from app.pipeline.robot_path import plan_robot_path  # noqa: E402
from app.robot import client as client_mod  # noqa: E402
from app.robot.client import MG400Client, Segment, Trajectory, _DryLink  # noqa: E402
from app.robot.mg400 import Reply  # noqa: E402

STYLES = Path(__file__).parents[2] / "frontend" / "public" / "styles"
Z_DRAW, Z_TRAVEL = -167.0, -160.0


class PapelFalso:
    """Interpreta MovL y Arc como el controlador y guarda la tinta que dejan."""

    def __init__(self) -> None:
        self.moves: list[str] = []
        self.fallas: dict[int, bool] = {}
        self.ink: list[np.ndarray] = []
        self.at = (300.0, 0.0, Z_TRAVEL)

    def move(self, command: str) -> Reply:
        self.moves.append(command)
        # Falla pedida: el enlace se corta con la orden tomada (True) o perdida.
        tomada = self.fallas.pop(len(self.moves), None)
        if tomada is not False:
            self._run(command)
        return Reply(code=0 if tomada is None else -99999, value="")

    def _run(self, command: str) -> None:
        name, body = re.match(r"(\w+)\((.*)\)", command).groups()
        n = [float(part) for part in body.split(",") if "=" not in part]
        start = self.at
        if name == "MovL":
            assert len(n) == 4
            self.at = tuple(n[:3])
            path = np.array([start[:2], self.at[:2]])
        else:
            assert name == "Arc" and len(n) == 8, command
            via, self.at = n[:3], tuple(n[4:7])
            assert start[2] == via[2] == self.at[2], "un arco no cambia de altura"
            path = _arco(start, via, self.at)
        if start[2] == self.at[2] == Z_DRAW:
            self.ink.append(path)

    def dashboard(self, _command: str) -> Reply:
        return Reply(code=0, value="")

    def prepare(self, _percent: int = 20) -> None:
        return None

    def pose(self) -> tuple[float, float, float, float]:
        return (*self.at, 0.0)


def _arco(start, via, end) -> np.ndarray:
    """Arco por tres puntos, calculado aparte del código que se prueba."""
    a = np.array([[2 * (p[0] - start[0]), 2 * (p[1] - start[1])] for p in (via, end)])
    b = [p[0] ** 2 + p[1] ** 2 - start[0] ** 2 - start[1] ** 2 for p in (via, end)]
    c = np.linalg.solve(a, b)
    t0, tm, t1 = (math.atan2(p[1] - c[1], p[0] - c[0]) for p in (start, via, end))
    span = (t1 - t0) % (2 * math.pi)
    if (tm - t0) % (2 * math.pi) > span:
        span -= 2 * math.pi
    t = np.linspace(t0, t0 + span, 60)
    return c + math.dist(start[:2], c) * np.column_stack((np.cos(t), np.sin(t)))


def _distancia(points: np.ndarray, lines: list[np.ndarray]) -> float:
    """Lo más lejos que queda un punto de las líneas."""
    a = np.vstack([line[:-1] for line in lines])
    d = np.vstack([line[1:] for line in lines]) - a
    size = (d**2).sum(1) + 1e-12
    worst = 0.0
    for chunk in np.array_split(points, max(1, len(points) // 200)):
        u = chunk[:, None] - a
        s = np.clip((u * d).sum(2) / size, 0, 1)
        worst = max(worst, float(np.linalg.norm(u - s[..., None] * d, axis=2).min(1).max()))
    return worst


def _cliente(link, **extra) -> MG400Client:
    return MG400Client(
        link=link,
        z_draw=Z_DRAW,
        z_travel=Z_TRAVEL,
        origin_x=300.0,
        origin_y=0.0,
        x_sign=1,
        y_sign=1,
        wait_arrival=False,
        pace_lead_s=0.0,
        min_step_mm=0.0,
        **extra,
    )


def _dibujar(cliente: MG400Client, segments: list[Segment], size: tuple[float, float]) -> list[float]:
    avance: list[float] = []

    async def progreso(value: float, _segment: Segment) -> None:
        avance.append(value)

    asyncio.run(cliente.draw(Trajectory(segments, *size), progreso))
    return avance


def _circulo(radius: float = 20.0) -> np.ndarray:
    t = np.linspace(0, 2 * math.pi, 181)
    return 30.0 + radius * np.column_stack((np.cos(t), np.sin(t)))


def _segmento(path: np.ndarray, tolerance: float = 0.2) -> Segment:
    pieces = fit_stroke(path, tolerance)
    return Segment(
        "draw",
        sample(path[0], pieces).tolist(),
        [{"to": p.end, **({"via": p.via} if p.via else {})} for p in pieces],
    )


def test_un_circulo_son_tres_arcos_y_un_cuadrado_cuatro_rectas() -> None:
    pieces = fit_stroke(_circulo(), 0.1)
    assert len(pieces) == 3 and all(piece.via for piece in pieces)
    assert sum(piece.length for piece in pieces) == pytest.approx(2 * math.pi * 20, rel=0.001)

    lados = [np.linspace(a, b, 20) for a, b in (((0, 0), (9, 0)), ((9, 0), (9, 9)), ((9, 9), (0, 9)))]
    pieces = fit_stroke(np.vstack(lados), 0.1)
    assert [piece.end for piece in pieces] == [(9.0, 0.0), (9.0, 9.0), (0.0, 9.0)]
    assert not any(piece.via for piece in pieces)


def test_un_trazo_que_regresa_no_se_acorta() -> None:
    ida = np.column_stack((np.linspace(0, 10, 30), np.zeros(30)))
    pieces = fit_stroke(np.vstack((ida, ida[::-1])), 0.2)
    assert sum(piece.length for piece in pieces) == pytest.approx(20.0, abs=0.5)


def test_largo_de_arco() -> None:
    assert arc_length((1, 0), (0, 1), (-1, 0)) == pytest.approx(math.pi)
    assert arc_length((1, 0), (0, -1), (-1, 0)) == pytest.approx(math.pi)
    assert arc_length((0, 0), (1, 0), (2, 0)) == pytest.approx(2.0)


@pytest.mark.parametrize("rotate", [False, True])
@pytest.mark.parametrize("style", ["retrato", "anime"])
def test_el_retrato_sale_con_menos_ordenes_y_fiel(style: str, rotate: bool) -> None:
    mask, _ = vectorize_ops.trim_to_ink(
        vectorize_ops.mask_from_dark(cv2.imread(str(STYLES / f"{style}.jpg")))
    )
    height, width = mask.shape[:2]
    strokes = vectorize_ops.strokes_from_centerline(mask, min_length_px=10, bridge_gap_px=16)
    strokes = [stroke for stroke, _ in vectorize_ops.order_strokes(strokes)]
    caption_from = len(strokes)
    strokes, height = append_caption(strokes, width, height)

    def planear(use_arcs: bool) -> dict:
        return plan_robot_path(
            strokes, mask, width, height, caption_from=caption_from, target_width_mm=140.0,
            max_seconds=150.0, rotate=rotate, use_arcs=use_arcs,
        )

    rectas, arcos = planear(False)["stats"], planear(True)
    stats = arcos["stats"]
    # El plan con rectas ya usa 0.15 mm; los arcos ganan también a esa finura.
    assert stats["orders"] < 0.75 * rectas["orders"]
    assert stats["est_total_seconds"] < rectas["est_total_seconds"]

    papel = PapelFalso()
    size = (stats["target_width_mm"], stats["height_mm"])
    segments = [Segment(**segment) for segment in arcos["segments"]]
    avance = _dibujar(_cliente(papel), segments, size)

    assert avance[-1] == pytest.approx(1.0)
    assert avance == sorted(avance)
    assert sum(move.startswith("Arc(") for move in papel.moves) == stats["arcs"] > 100
    # Lo que ve el visitante es lo que queda en el papel, y al revés.
    centro = np.array([300.0 - size[0] / 2, -size[1] / 2])
    vista = [np.array(s.points) + centro for s in segments if s.type == "draw"]
    assert _distancia(np.vstack(vista), papel.ink) < 0.05
    assert _distancia(np.vstack(papel.ink), vista) < 0.05


@pytest.mark.parametrize("tomada", [True, False])
def test_un_corte_de_red_no_repite_el_arco(monkeypatch, tomada: bool) -> None:
    """Si la orden ya se había tomado, otro `Arc` igual dibujaría una curva nueva."""
    segment = _segmento(_circulo())
    papel = PapelFalso()
    cliente = _cliente(papel)

    async def reconectar() -> None:
        cliente._link = papel

    monkeypatch.setattr(cliente, "connect", reconectar)
    # Subir, bajar y el primer arco; se corta el segundo.
    papel.fallas = {4: tomada}
    _dibujar(cliente, [segment], (60.0, 60.0))

    arcos = [move for move in papel.moves if move.startswith("Arc(")]
    assert len(arcos) == len(set(arcos)) == 3
    # Nada se sale del círculo ni se queda el dibujo sin terminar.
    tinta = np.vstack(papel.ink) - [300.0, 0.0]
    assert np.hypot(*tinta.T).max() < 20.01
    assert papel.ink[-1][-1] == pytest.approx([320.0, 0.0], abs=0.01)


def test_si_el_inicio_no_cupo_el_arco_sale_como_rectas(monkeypatch) -> None:
    segment = _segmento(_circulo())
    papel = PapelFalso()
    cliente = _cliente(papel)
    real = cliente._goto
    arcos = []

    async def saltar_el_primero(*args, **kwargs) -> bool:
        if kwargs.get("via") is not None:
            arcos.append(args)
            if len(arcos) == 1:
                return False
        return await real(*args, **kwargs)

    monkeypatch.setattr(cliente, "_goto", saltar_el_primero)
    _dibujar(cliente, [segment], (60.0, 60.0))
    assert sum(move.startswith("Arc(") for move in papel.moves) == 1


def test_el_modo_seco_guarda_el_final_del_arco() -> None:
    link = _DryLink()
    link.move("Arc(1.0,2.0,3.0,4.0,5.0,6.0,7.0,8.0,SpeedL=50,AccL=100,CP=100)")
    assert link.pose() == (5.0, 6.0, 7.0, 8.0)


def test_robot_arcs_apaga_los_arcos(monkeypatch) -> None:
    monkeypatch.setenv("ROBOT_ARCS", "0")
    assert client_mod.arcs_enabled() is False
    monkeypatch.setenv("ROBOT_ARCS", "1")
    assert client_mod.arcs_enabled() is True

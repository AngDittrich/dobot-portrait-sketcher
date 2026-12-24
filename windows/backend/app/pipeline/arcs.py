"""Convierte un trazo denso en pocas rectas y arcos.

Una curva partida en rectas cortas cuesta una orden por vértice. El MG400
acepta `Arc(medio, final)`, así que la misma curva cabe en una orden larga: el
controlador recibe menos mensajes y la línea se aparta menos del dibujo.

Aquí todo está en milímetros. Cada pieza empieza donde terminó la anterior.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

# Un radio menor es un punto para el lápiz; uno mayor ya es una recta.
MIN_RADIUS_MM = 0.5
MAX_RADIUS_MM = 500.0
# El controlador define el arco con tres puntos. Muy juntos no definen un
# círculo confiable, así que un tramo corto sale como recta.
MIN_ARC_MM = 1.0
# Menos de media vuelta: la distancia al final siempre baja y el cliente puede
# reconocer la llegada igual que en una recta.
MAX_SWEEP_RAD = math.pi * 0.95
# Separación entre la vista previa (puntos) y el arco que dibuja el robot.
SAMPLE_ERROR_MM = 0.03


@dataclass(frozen=True)
class Piece:
    """Una orden de dibujo: recta hasta `end`, o arco que pasa por `via`."""

    end: tuple[float, float]
    length: float
    via: tuple[float, float] | None = None


@dataclass(frozen=True)
class _Circle:
    cx: float
    cy: float
    radius: float
    start: float
    sweep: float

    def at(self, fraction: float) -> tuple[float, float]:
        angle = self.start + self.sweep * fraction
        return (
            self.cx + self.radius * math.cos(angle),
            self.cy + self.radius * math.sin(angle),
        )


def arc_length(
    start: tuple[float, float], via: tuple[float, float], end: tuple[float, float]
) -> float:
    """Largo del arco que sale de `start`, pasa por `via` y termina en `end`."""
    found = _circle(start, via, end)
    if found is None:
        return math.dist(start, via) + math.dist(via, end)
    cx, cy, radius, turn = found
    first = math.atan2(start[1] - cy, start[0] - cx)
    last = math.atan2(end[1] - cy, end[0] - cx)
    return radius * (((last - first) * turn) % (2 * math.pi))


def fit_stroke(points: np.ndarray, tolerance_mm: float) -> list[Piece]:
    """Piezas que siguen el trazo sin apartarse más de `tolerance_mm`."""
    path = _without_repeats(np.asarray(points, dtype=np.float64))
    pieces: list[Piece] = []
    index = 0
    while index < len(path) - 1:
        line_to = _farthest(path, index, lambda part: _fits_line(part, tolerance_mm))
        arc_to = _farthest(path, index, lambda part: _fit_arc(part, tolerance_mm) is not None)
        circle = _fit_arc(path[index : arc_to + 1], tolerance_mm) if arc_to > line_to else None
        if circle is None:
            end = path[line_to]
            pieces.append(Piece(end=_pair(end), length=math.dist(path[index], end)))
            index = line_to
        else:
            pieces.append(
                Piece(
                    end=_pair(path[arc_to]),
                    length=circle.radius * abs(circle.sweep),
                    via=circle.at(0.5),
                )
            )
            index = arc_to
    return pieces


def sample(start: tuple[float, float], pieces: list[Piece]) -> np.ndarray:
    """Polilínea de lo que va a dibujar el robot, para la vista previa."""
    path = [_pair(start)]
    for piece in pieces:
        found = _circle(path[-1], piece.via, piece.end) if piece.via is not None else None
        if found is not None:
            cx, cy, radius, turn = found
            first = math.atan2(path[-1][1] - cy, path[-1][0] - cx)
            sweep = turn * piece.length / radius
            step = 2 * math.acos(max(0.0, 1 - SAMPLE_ERROR_MM / radius))
            count = max(2, math.ceil(abs(sweep) / step))
            circle = _Circle(cx, cy, radius, first, sweep)
            path.extend(circle.at(number / count) for number in range(1, count))
        path.append(piece.end)
    return np.asarray(path, dtype=np.float64)


def _pair(point) -> tuple[float, float]:
    return float(point[0]), float(point[1])


def _without_repeats(points: np.ndarray) -> np.ndarray:
    if len(points) < 2:
        return points
    keep = np.ones(len(points), dtype=bool)
    keep[1:] = np.hypot(*np.diff(points, axis=0).T) > 1e-6
    return points[keep]


def _farthest(path: np.ndarray, index: int, fits: Callable[[np.ndarray], bool]) -> int:
    """Último punto al que llega una sola pieza desde `index`."""
    last = len(path) - 1
    if fits(path[index:]):
        return last
    best = index + 1
    step = 2
    misses = 0
    while index + step <= last:
        if fits(path[index : index + step + 1]):
            best = index + step
            misses = 0
        elif step >= 4:
            misses += 1
            if misses >= 2:
                break
        step = step + 1 if step < 4 else int(step * 1.4) + 1
    for candidate in range(min(last, best + 40), best, -1):
        if fits(path[index : candidate + 1]):
            return candidate
    return best


def _fits_line(part: np.ndarray, tolerance: float) -> bool:
    delta = part[-1] - part[0]
    length = math.hypot(*delta)
    if length < 1e-9:
        return False
    offset = part - part[0]
    along = offset @ delta / length
    if along.min() < -tolerance or along.max() > length + tolerance:
        return False
    if (np.diff(along) < -tolerance).any():
        return False
    across = np.abs(offset[:, 0] * delta[1] - offset[:, 1] * delta[0]) / length
    return bool(across.max() <= tolerance)


def _fit_arc(part: np.ndarray, tolerance: float) -> _Circle | None:
    if len(part) < 4:
        return None
    found = _circle(part[0], part[len(part) // 2], part[-1])
    if found is None:
        return None
    cx, cy, radius, turn = found
    if not MIN_RADIUS_MM <= radius <= MAX_RADIUS_MM:
        return None
    dx, dy = part[:, 0] - cx, part[:, 1] - cy
    if np.abs(np.hypot(dx, dy) - radius).max() > tolerance:
        return None
    angles = np.unwrap(np.arctan2(dy, dx))
    swept = (angles - angles[0]) * turn
    total = float(swept[-1])
    if not 0 < total <= MAX_SWEEP_RAD or total * radius < MIN_ARC_MM:
        return None
    # El trazo no puede salirse de los extremos ni regresar sobre sí mismo.
    if swept.min() * radius < -tolerance or (swept.max() - total) * radius > tolerance:
        return None
    if (np.diff(swept) * radius < -tolerance).any():
        return None
    # Los vértices caen en el círculo, pero una recta larga entre dos de ellos
    # se aparta por la flecha: ahí el original era recto y no un arco.
    middle = (part[1:] + part[:-1]) / 2
    sag = radius - np.hypot(middle[:, 0] - cx, middle[:, 1] - cy)
    if sag.max() > tolerance:
        return None
    return _Circle(cx, cy, radius, float(angles[0]), turn * total)


def _circle(start, via, end) -> tuple[float, float, float, int] | None:
    """Centro, radio y sentido (1 o -1) del círculo por tres puntos."""
    ax, ay = float(via[0] - start[0]), float(via[1] - start[1])
    bx, by = float(end[0] - start[0]), float(end[1] - start[1])
    cross = 2.0 * (ax * by - ay * bx)
    if abs(cross) < 1e-9:
        return None
    a2, b2 = ax * ax + ay * ay, bx * bx + by * by
    ux, uy = (by * a2 - ay * b2) / cross, (ax * b2 - bx * a2) / cross
    return float(start[0]) + ux, float(start[1]) + uy, math.hypot(ux, uy), 1 if cross > 0 else -1

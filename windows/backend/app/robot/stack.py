"""Pila de hojas: el papel baja cada vez que alguien se lleva su retrato.

Las tres esquinas se enseñan tocando la hoja de arriba. A partir de ahí cada
retrato quita una hoja, y la altura de dibujo baja el grueso de esa hoja. El
grueso sale de medir la pila entera, así que el lápiz nunca baja más que el
alto medido: si el conteo se equivoca, no llega a la mesa.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from app.robot.frame import Frame

DATA = Path(__file__).resolve().parents[4] / "data"
# El simulador lleva su propia cuenta: ensayar no mueve la de la cabina real.
PATH = DATA / "pila.json"
SIM_PATH = DATA / "pila_simulada.json"

MIN_SHEET_MM = 0.04
MAX_SHEET_MM = 0.6
MAX_SHEETS = 1000
# Más alto que esto las hojas se resbalan y las esquinas ya no coinciden.
MAX_HEIGHT_MM = 60.0
# Con menos hojas de diferencia, el error de tocar el papel pesa más que ellas.
MIN_MEASURE_SHEETS = 15
LOW_SHEETS = 10
# Dos alturas más cercanas que esto son la misma esquina.
SAME_MM = 0.02
# Hasta aquí da igual con qué hoja se enseñó cada esquina.
MIXED_MM = 0.2

logger = logging.getLogger("robot")


class StackError(ValueError):
    """La cuenta de hojas no se puede usar así."""


@dataclass(frozen=True)
class Stack:
    """`taught` son las hojas que había al enseñar las esquinas; `left`, las de ahora."""

    taught: int
    left: int
    sheet_mm: float

    @property
    def drop_mm(self) -> float:
        """Cuánto bajó el papel desde que se enseñaron las esquinas."""
        # Con cero hojas queda la altura de la última: abajo solo hay mesa.
        return (self.taught - max(1, self.left)) * self.sheet_mm

    def summary(self) -> dict:
        return {
            "taught": self.taught,
            "left": self.left,
            "sheet_mm": round(self.sheet_mm, 4),
            "drop_mm": round(self.drop_mm, 2),
            "low": self.left <= LOW_SHEETS,
        }


def start(sheets: object, height_mm: object) -> Stack:
    """Pila nueva, con las esquinas enseñadas sobre su primera hoja."""
    count = _count(sheets)
    if count < 1:
        raise StackError("pon al menos una hoja")
    try:
        height = float(height_mm)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise StackError("el alto de la pila tiene que ser un número") from exc
    _check_height(height)
    return Stack(count, count, _sheet(height / count))


def refill(stack: Stack, sheets: object) -> Stack:
    """Se cambió la pila por otra del mismo papel con `sheets` hojas."""
    count = _count(sheets)
    if count < 1:
        raise StackError("pon al menos una hoja")
    _check_height(count * stack.sheet_mm)
    return replace(stack, left=count)


def adjust(stack: Stack, delta: object) -> Stack:
    """Corrige la cuenta: alguien se llevó dos hojas o dejó la suya."""
    try:
        moved = int(delta)  # type: ignore[call-overload]
    except (TypeError, ValueError) as exc:
        raise StackError("la corrección tiene que ser un entero") from exc
    return replace(stack, left=_count(stack.left + moved))


def use_sheet(stack: Stack) -> Stack:
    return replace(stack, left=max(0, stack.left - 1))


def measure(stack: Stack, frame: Frame, x: float, y: float, z: float) -> Stack:
    """Recalcula el grueso con la punta tocando la hoja de arriba."""
    used = stack.taught - stack.left
    if stack.left < 1:
        raise StackError("no quedan hojas para medir")
    if abs(used) < MIN_MEASURE_SHEETS:
        raise StackError(
            f"faltan hojas para medir bien: hazlo cuando se hayan usado {MIN_MEASURE_SHEETS} o más"
        )
    return replace(stack, sheet_mm=_sheet((plane_z(frame, x, y) - z) / used))


def plane_z(frame: Frame, x: float, y: float) -> float:
    """Altura enseñada de la hoja en un punto del robot."""
    ux, uy, uz = (getattr(frame.tr, n) - getattr(frame.tl, n) for n in ("x", "y", "z"))
    vx, vy, vz = (getattr(frame.bl, n) - getattr(frame.tl, n) for n in ("x", "y", "z"))
    det = ux * vy - uy * vx
    if abs(det) < 1e-6:
        raise StackError("las esquinas no forman una hoja")
    dx, dy = x - frame.tl.x, y - frame.tl.y
    a, b = (dx * vy - dy * vx) / det, (ux * dy - uy * dx) / det
    if not (-0.05 <= a <= 1.05 and -0.05 <= b <= 1.05):
        raise StackError("la punta está fuera de la hoja: llévala encima y toca el papel")
    twist = frame.tl.z + frame.br.z - frame.tr.z - frame.bl.z
    return frame.tl.z + a * uz + b * vz + a * b * twist


def retaught(stack: Stack, before: Frame | None, after: Frame | None) -> Stack:
    """Ajusta la cuenta al guardar esquinas: las nuevas valen para la pila de ahora."""
    if after is None or before is None:
        return replace(stack, taught=max(1, stack.left))
    changes = [abs(getattr(after, name).z - getattr(before, name).z) for name in ("tl", "tr", "bl")]
    drop = abs(stack.drop_mm)
    if drop <= MIXED_MM:
        return replace(stack, taught=max(1, stack.left)) if max(changes) > SAME_MM else stack
    # Poner la hoja a escuadra corre un poco las otras: solo cuenta como tomada
    # la esquina que se movió más cerca de lo que bajó la pila que de nada.
    moved = [change > drop / 2 for change in changes]
    if not any(moved):
        return stack
    if not all(moved):
        raise StackError(
            f"la pila cambió {drop:.1f} mm desde que se enseñaron las esquinas: "
            "vuelve a tomar las tres"
        )
    return replace(stack, taught=max(1, stack.left))


def same_corners(left: Frame | None, right: Frame | None) -> bool:
    """¿Son las esquinas guardadas? Unas recién tomadas ya están a la altura de hoy."""
    if left is None or right is None:
        return left is right
    return all(
        abs(getattr(getattr(left, name), axis) - getattr(getattr(right, name), axis)) <= SAME_MM
        for name in ("tl", "tr", "bl", "br")
        for axis in ("x", "y", "z")
    )


def load(simulated: bool) -> Stack | None:
    path = SIM_PATH if simulated else PATH
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return Stack(max(1, _count(raw["taught"])), _count(raw["left"]), _sheet(float(raw["sheet_mm"])))
    except FileNotFoundError:
        return None
    except (OSError, KeyError, TypeError, ValueError) as exc:
        # Sin cuenta el lápiz iría a la altura de una pila que ya no está.
        raise StackError(f"{path.name} no se pudo leer: vuelve a registrar la pila") from exc


def save(stack: Stack | None, simulated: bool) -> None:
    path = SIM_PATH if simulated else PATH
    if stack is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    # Se escribe aparte y se cambia de golpe: un apagón no deja la cuenta a medias.
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(asdict(stack), indent=2) + "\n", encoding="utf-8")
    partial.replace(path)


def _count(value: object) -> int:
    try:
        count = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError) as exc:
        raise StackError("el número de hojas tiene que ser un entero") from exc
    if count < 0 or count > MAX_SHEETS:
        raise StackError(f"las hojas van de 0 a {MAX_SHEETS}")
    return count


def _check_height(height: float) -> None:
    if not 0 < height <= MAX_HEIGHT_MM:
        raise StackError(f"la pila puede medir hasta {MAX_HEIGHT_MM:.0f} mm de alto")


def _sheet(value: float) -> float:
    if not MIN_SHEET_MM <= value <= MAX_SHEET_MM:
        raise StackError(
            f"cada hoja saldría de {value:.2f} mm; lo normal es cerca de 0.1. Revisa el número y el alto"
        )
    return value

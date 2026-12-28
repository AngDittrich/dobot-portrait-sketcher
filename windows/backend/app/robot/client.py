"""Cliente del robot.

`MockRobotClient` reproduce la línea de tiempo del dibujo sin hardware.
`MG400Client` manda la misma trayectoria por el enlace TCP de `mg400.py`
(`MovL` con el lápiz abajo en los trazos y arriba en los viajes).
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from app.pipeline.arcs import arc_length
from app.pipeline.vectorize import MEASURED_SPEED_MM_S
from app.robot import feedback as feedback_ops
from app.robot import frame as frame_ops
from app.robot import sheet as sheet_ops
from app.robot.frame import Frame

logger = logging.getLogger("robot")

# Una respuesta más lenta que esto suele ser la cola del controlador llena.
SLOW_REPLY_S = 1.0
# Cada cuántas órdenes se imprime el avance en nivel INFO.
LOG_EVERY = 50
# El firmware no llega a la velocidad pedida: con SpeedL=20 se midieron
# 17.3 mm/s en tramos de 30 mm. Sirve para calcular cuánto tarda cada orden.
PACE_EFFICIENCY = 0.865
# Colchón de órdenes encoladas. Suficiente para que el brazo no se pare entre
# puntos, y muy por debajo de las ~44-48 que caben antes del -30000.
DEFAULT_PACE_LEAD_S = 1.0
# Aceleración de la pluma. El cliente mandaba AccL = SpeedL (=20 mm/s²), tan
# bajo que en pasos de 1.5 mm el brazo no pasaba de 4 mm/s. El techo del
# firmware es 100: por encima responde -40005 (fuera de rango).
DEFAULT_ACC_MM_S2 = 100.0
MAX_ACC_MM_S2 = 100.0
MIN_ACC_MM_S2 = 1.0
# Solo se descartan puntos prácticamente repetidos. La simplificación que
# limita el número de órdenes ocurre antes, en robot_path.py; saltar por
# distancia aquí borra ojos, letras y bucles pequeños en el papel.
DEFAULT_MIN_STEP_MM = 0.3

# El cliente no inventa conectores. Las uniones las decide robot_path.py y
# solo cuando el hueco ya está cubierto de tinta; las manda como trazo `draw`.
DEFAULT_JOIN_GAP_MM = 0.0
# Confirmación de llegada: se lee la pose hasta que el brazo está a 0.5 mm.
ARRIVAL_TOLERANCE_MM = 0.5
# Cada lectura ya cuesta una ida y vuelta por la red; dormir 0.1 s encima
# dejaba la cola vacía y el brazo frenando en cada vértice.
ARRIVAL_POLL_S = 0.03
ARRIVAL_EXTRA_S = 6.0
# Dos lecturas que no se mueven más que esto: el brazo está quieto.
_STILL_MM = 0.1
# El 30004 manda la pose cada 8 ms sin preguntar. Más vieja que esto no sirve
# para seguir la punta y se vuelve a `GetPose()`.
FEEDBACK_POSE_MAX_AGE_S = 0.1
# Dos lecturas del 30004 pueden caer tan juntas que un brazo que apenas arranca
# parezca quieto. Se comparan separadas lo que tardaba un `GetPose()`.
_STILL_WINDOW_S = 0.09
# Una espera más larga que esto cuenta como pausa en el registro del trabajo.
LONG_WAIT_S = 0.5
# Velocidad global del controlador. SpeedFactor y el SpeedL de cada MovL son
# porcentajes y se multiplican: con los dos en 75 el brazo iba al 56 %.
GLOBAL_SPEED_PERCENT = 100
# Las velocidades y la aceleración de este archivo se midieron con
# SpeedFactor(20): ahí SpeedL=20 daba ~17 mm/s y AccL=100, ~100 mm/s².
MEASURED_GLOBAL_PERCENT = 20
# J4 solo se revisa cada tantas subidas de lápiz. Leerla en cada viaje
# vaciaba la cola y paraba el brazo 50 veces por retrato.
J4_CHECK_EVERY = 10
# A un par de milímetros la punta ya está en el punto. Exigir 0.5 mm y, si no,
# reiniciar el controlador deja el brazo quieto el colchón entero (6 s) entre
# cada serie de trazos. Más holgura bajaría el lápiz antes de llegar.
_SETTLED_MM = 2.5
_SETTLED_S = 0.4
# Órdenes en vuelo. Con 3, cada orden esperaba una lectura de pose y la cola
# se vaciaba en cada vértice: el brazo frenaba a cero entre pasos de 2 mm.
# 15 sigue muy por debajo de las ~44 que caben antes del -30000, y `_pace`
# frena el envío: no es el flujo continuo que tumbaba el socket.
DEFAULT_PIPELINE = 15
# J4 es la muñeca del tool. Con el lápiz fuera del eje, girarla corre la punta,
# así que se queda siempre en este ángulo. En el MG400, R = J1 + J4: el R de
# cada punto se calcula con el J1 que ese punto exige.
J4_FIXED = -50.0
J4_TOLERANCE_DEG = 1.0
# Un envío con la palanca a fondo y el slider en 100. 4 mm no dejaba llegar
# a la velocidad pedida: el brazo solo aceleraba y frenaba.
PAD_STEP_MM = 50.0
PAD_J4_DEG = 8.0
PAD_J4_LIMIT = 170.0
# mm/s con slider 100 y la palanca a fondo. Sirve para no encolar de más.
PAD_SPEED_MM_S = 400.0
# Segundos de movimiento que pueden ir por delante. Más, y la cola se llena
# y el brazo se traba; menos, y se queda esperando la siguiente orden.
PAD_LEAD_S = 0.2
# El MG400 no puede estar en el origen. Un GetPose de 0 tras una alarma, mandado
# como MovL, cierra el puerto del controlador.
PAD_POSE_MIN_MM = 50.0

# Movimiento sostenido de Calibración (modo Continuo): el brazo avanza mientras
# llegan órdenes. Cada una es corta y no sale hasta que la punta casi alcanza a
# la anterior; así, al soltar o si se corta la red, solo queda este tiempo de
# recorrido. No depende de Stop(), que el MG400 real contesta con -10000.
HOLD_STEP_S = 0.15
HOLD_LEAD_S = 0.15
HOLD_SPEED_MAX = 20.0
# Bajando va más lento: la punta puede llegar al papel con el botón apretado.
HOLD_LOWER_MAX = 5.0
HOLD_FACTOR = 20
HOLD_STUCK_S = 2.0
HOLD_AXES = {
    f"{name}{sign}": (index, 1 if sign == "+" else -1)
    for index, name in enumerate(("X", "Y", "Z"))
    for sign in "+-"
}


def effective_speed_mm_s(
    distance_mm: float,
    speed_mm_s: float,
    acc_mm_s2: float = DEFAULT_ACC_MM_S2,
) -> float:
    """Velocidad media real de una orden corta.

    En un tramo corto el brazo no llega a la velocidad pedida: apenas acelera
    y frena, así que manda la aceleración. El modelo v = sqrt(acc × paso)
    cuadra con lo medido en el MG400 (AccL=100 y paso 1.5 mm ≈ 12 mm/s).
    """
    if speed_mm_s <= 0:
        return 0.0
    distance = max(0.0, float(distance_mm))
    acc = max(MIN_ACC_MM_S2, float(acc_mm_s2))
    return max(0.001, min(float(speed_mm_s), (acc * distance) ** 0.5))


def pace_gap_s(
    distance_mm: float,
    speed_mm_s: float,
    acc_mm_s2: float = DEFAULT_ACC_MM_S2,
) -> float:
    """Segundos que el brazo tarda en recorrer una orden."""
    if speed_mm_s <= 0:
        return 0.0
    speed = effective_speed_mm_s(distance_mm, speed_mm_s, acc_mm_s2) * PACE_EFFICIENCY
    return max(0.0, float(distance_mm)) / speed


def _stick(value: float) -> float:
    """Palanca o gatillo normalizado a ±1. Lo que no es un número cuenta como quieto."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number:  # NaN
        return 0.0
    return max(-1.0, min(1.0, number))


def pad_deltas(
    x: float,
    y: float,
    z: float,
    j4: float,
    speed: int,
    *,
    mm: float | None = None,
) -> tuple[float, float, float, float] | None:
    """Paso en mm (x, y, z) y grados de J4. None si no hay nada que mover.

    `mm` es el paso fijo de la cruceta: 1 mm en el eje que venga con signo,
    sin escalar por el slider y sin girar la muñeca.
    """
    rate = min(100, max(1, int(speed)))
    sx, sy, sz, sj = _stick(x), _stick(y), _stick(z), _stick(j4)
    if mm is not None:
        try:
            size = float(mm)
        except (TypeError, ValueError):
            return None
        size = min(PAD_STEP_MM, max(0.0, size))
        if size == 0:
            return None
        dx = size if sx > 0 else -size if sx < 0 else 0.0
        dy = size if sy > 0 else -size if sy < 0 else 0.0
        dz = size if sz > 0 else -size if sz < 0 else 0.0
        if dx == 0 and dy == 0 and dz == 0:
            return None
        return (dx, dy, dz, 0.0)
    scale = PAD_STEP_MM * rate / 100.0
    dx, dy, dz = sx * scale, sy * scale, sz * scale
    dj4 = sj * PAD_J4_DEG * rate / 100.0
    if abs(dx) < 1e-9 and abs(dy) < 1e-9 and abs(dz) < 1e-9 and abs(dj4) < 1e-9:
        return None
    return (dx, dy, dz, dj4)


def _recorte_alcance(
    x0: float, y0: float, x1: float, y1: float
) -> tuple[float, float] | None:
    """Recorta el paso al anillo donde el MG400 llega.

    None si el destino se sale y el brazo ya está en ese borde: seguir
    mandando puntos hacia la columna acaba en un MovL al origen y el
    controlador cierra el puerto.
    """
    from app.robot.frame import REACH_MAX_MM, REACH_MIN_MM

    destino = math.hypot(x1, y1)
    if REACH_MIN_MM <= destino <= REACH_MAX_MM:
        return (x1, y1)
    origen = math.hypot(x0, y0)
    if destino < REACH_MIN_MM:
        if origen <= REACH_MIN_MM + 1.0:
            return None
        return _corte_circulo(x0, y0, x1, y1, REACH_MIN_MM)
    if origen >= REACH_MAX_MM - 1.0:
        return None
    return _corte_circulo(x0, y0, x1, y1, REACH_MAX_MM)


def _hold_reach(x0: float, y0: float, x1: float, y1: float) -> tuple[float, float] | None:
    """Como `_recorte_alcance`, pero deja volver si la punta ya está fuera del anillo."""
    from app.robot.frame import REACH_MAX_MM, REACH_MIN_MM

    before, after = math.hypot(x0, y0), math.hypot(x1, y1)
    if (before < REACH_MIN_MM and after > before) or (before > REACH_MAX_MM and after < before):
        return (x1, y1)
    return _recorte_alcance(x0, y0, x1, y1)


def _corte_circulo(
    x0: float, y0: float, x1: float, y1: float, radio: float
) -> tuple[float, float]:
    """Intersección del segmento con el círculo, del lado de (x0, y0)."""
    dx, dy = x1 - x0, y1 - y0
    a = dx * dx + dy * dy
    if a < 1e-9:
        largo = math.hypot(x1, y1) or 1.0
        return (x1 / largo * radio, y1 / largo * radio)
    b = 2.0 * (x0 * dx + y0 * dy)
    c = x0 * x0 + y0 * y0 - radio * radio
    disco = b * b - 4.0 * a * c
    if disco < 0:
        largo = math.hypot(x1, y1) or 1.0
        return (x1 / largo * radio, y1 / largo * radio)
    raiz = math.sqrt(disco)
    veces = ((-b - raiz) / (2.0 * a), (-b + raiz) / (2.0 * a))
    dentro = [t for t in veces if 0.0 <= t <= 1.0]
    t = min(dentro) if dentro else max(0.0, min(1.0, veces[0]))
    return (x0 + t * dx, y0 + t * dy)


@dataclass
class Segment:
    """Un tramo de la trayectoria: `draw` dibuja, `travel` mueve con el lápiz arriba."""

    type: str
    points: list[list[float]] = field(default_factory=list)
    # Órdenes del trazo: `{"to": [x, y]}` es recta y con `"via"` es arco. Sin
    # ellas se manda una recta por punto.
    moves: list[dict] = field(default_factory=list)

    @property
    def length(self) -> float:
        total = 0.0
        for (x0, y0), (x1, y1) in zip(self.points, self.points[1:]):
            total += ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        return total


@dataclass
class Trajectory:
    """Trayectoria completa en milímetros."""

    segments: list[Segment] = field(default_factory=list)
    width_mm: float = 0.0
    height_mm: float = 0.0

    @property
    def total_length(self) -> float:
        return sum(segment.length for segment in self.segments)

    @property
    def draw_length(self) -> float:
        return sum(segment.length for segment in self.segments if segment.type == "draw")

    @property
    def travel_length(self) -> float:
        return sum(segment.length for segment in self.segments if segment.type == "travel")


ProgressCallback = Callable[[float, Segment], Awaitable[None]]


class DrawCancelled(Exception):
    """El visitante o el panel cortaron el dibujo antes de que terminara."""


class RobotClient:
    """Interfaz común de los clientes de robot."""

    name = "base"

    async def connect(self) -> None:  # pragma: no cover - interfaz
        raise NotImplementedError

    async def draw(
        self,
        trajectory: Trajectory,
        on_progress: ProgressCallback,
        *,
        sheet_mm: bool = False,
    ) -> None:
        raise NotImplementedError  # pragma: no cover - interfaz


class MockRobotClient(RobotClient):
    """Simulador: mismo ritmo que el robot, sin hardware."""

    name = "mock"

    def __init__(self, speed_mm_s: float = MEASURED_SPEED_MM_S, time_scale: float | None = None) -> None:
        self.speed_mm_s = speed_mm_s
        # `time_scale` permite acelerar la demo (0.2 = cinco veces más rápido).
        self.time_scale = (
            time_scale if time_scale is not None else float(os.environ.get("ROBOT_TIME_SCALE", "1.0"))
        )
        self._cancel = False

    async def connect(self) -> None:
        return None

    async def cancel(self) -> None:
        self._cancel = True

    async def finish_cancel(self) -> None:
        self._cancel = False

    async def draw(
        self,
        trajectory: Trajectory,
        on_progress: ProgressCallback,
        *,
        sheet_mm: bool = False,
    ) -> None:
        del sheet_mm  # el simulador no tiene hoja: recorre los trazos igual
        total = trajectory.total_length or 1.0
        done = 0.0
        for segment in trajectory.segments:
            if self._cancel:
                raise DrawCancelled()
            length = segment.length
            if segment.type == "draw":
                duration = length / max(1.0, self.speed_mm_s)
            else:
                # Los viajes con el lápiz arriba son más rápidos.
                duration = length / max(1.0, self.speed_mm_s * 1.6)
            remaining = duration * self.time_scale
            while remaining > 0:
                if self._cancel:
                    raise DrawCancelled()
                step = min(0.1, remaining)
                await asyncio.sleep(step)
                remaining -= step
            done += length
            await on_progress(min(1.0, done / total), segment)
        if self._cancel:
            raise DrawCancelled()


class _DryLink:
    """Enlace de mentira para el modo seco: acepta órdenes y no abre sockets."""

    def __init__(self) -> None:
        self._target: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)

    def move(self, command: str) -> object:
        from app.robot.mg400 import Reply

        parts = command[command.find("(") + 1 : command.find(")")].split(",")
        if command.startswith("Arc("):
            # Los cuatro primeros son el punto medio; el destino va después.
            parts = parts[4:]
        try:
            self._target = (float(parts[0]), float(parts[1]), float(parts[2]), float(parts[3]))
        except (IndexError, ValueError):
            pass
        return Reply(code=0, value="")

    def dashboard(self, _command: str) -> object:
        from app.robot.mg400 import Reply

        return Reply(code=0, value="")

    def prepare(self, _percent: int = 20) -> None:
        return None

    def sync(self) -> None:
        return None

    def pose(self) -> tuple[float, float, float, float]:
        """En modo seco no hay brazo que esperar: la pose es el último destino."""
        return self._target


class MG400Client(RobotClient):
    """Dibuja una trayectoria en el MG400 usando `MG400Link.move`."""

    name = "mg400"

    def __init__(
        self,
        link: object | None = None,
        *,
        host: str = "192.168.10.55",
        user: int = 0,
        tool: int = 0,
        z_draw: float,
        z_travel: float,
        r: float = 0.0,
        speed_factor: int = 20,
        origin_x: float = 0.0,
        origin_y: float = 0.0,
        x_sign: int = -1,
        y_sign: int = -1,
        dry_run: bool = False,
        cp_draw: int = 100,
        r_far: float | None = None,
        far_x: float | None = None,
        far_y: float | None = None,
        move_timeout_s: float = 60.0,
        queue_retry_s: float = 0.2,
        queue_retries: int = 200,
        acc_mm_s2: float = DEFAULT_ACC_MM_S2,
        pace_lead_s: float = DEFAULT_PACE_LEAD_S,
        min_step_mm: float = DEFAULT_MIN_STEP_MM,
        join_gap_mm: float = DEFAULT_JOIN_GAP_MM,
        wait_arrival: bool = True,
        arrival_tolerance_mm: float = ARRIVAL_TOLERANCE_MM,
        arrival_poll_s: float = ARRIVAL_POLL_S,
        arrival_extra_s: float = ARRIVAL_EXTRA_S,
        reconnects: int = 30,
        pipeline: int = DEFAULT_PIPELINE,
        unstick_resets: int = 3,
        unstick_sleep_s: float = 6.0,
        connect_retries: int = 3,
        connect_retry_s: float = 0.6,
        frame: Frame | None = None,
        lift_mm: float = frame_ops.DEFAULT_LIFT_MM,
        margin_mm: float = frame_ops.DEFAULT_MARGIN_MM,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        global_speed: int = GLOBAL_SPEED_PERCENT,
        j4_fixed: float = J4_FIXED,
        feedback_pose: bool = True,
    ) -> None:
        self._link = link
        self.global_speed = min(100, max(1, int(global_speed)))
        self._stage_link = link
        self.move_timeout_s = move_timeout_s
        self.queue_retry_s = queue_retry_s
        self.queue_retries = queue_retries
        self.acc_mm_s2 = min(MAX_ACC_MM_S2, max(MIN_ACC_MM_S2, float(acc_mm_s2)))
        self.pace_lead_s = pace_lead_s
        self.min_step_mm = max(0.0, float(min_step_mm))
        self.join_gap_mm = max(0.0, float(join_gap_mm))
        self.wait_arrival = wait_arrival
        self.pipeline = max(1, int(pipeline))
        # (x, y, distancia, velocidad, mm de tinta, segmento, recorta esquina)
        self._pending: list[tuple[float, float, float, int, float, Segment | None, bool]] = []
        # Último destino mandado: ahí se para el brazo cuando termina la cola.
        self._queue_end: tuple[float, float] | None = None
        self._queue_idle = False
        self._travels = 0
        self.last_pose: tuple[float, float, float, float] | None = None
        # J4 que el control dejó girado. None: se usa j4_fixed (-50).
        self.pad_j4: float | None = None
        self._pad_factor_set = False
        self._pad_target: tuple[float, float, float] | None = None
        self._pad_due: float | None = None
        # Gesto del modo Continuo: el que se está atendiendo y el que ya se soltó.
        self._hold_id: int | None = None
        self._hold_dead: int | None = None
        self._hold_target: tuple[float, float, float] | None = None
        self._hold_due = 0.0
        self.arrival_tolerance_mm = arrival_tolerance_mm
        self.arrival_poll_s = arrival_poll_s
        self.arrival_extra_s = arrival_extra_s
        self.reconnects = int(reconnects)
        self._reconnects_left = self.reconnects
        self.unstick_resets = max(0, int(unstick_resets))
        self.unstick_sleep_s = float(unstick_sleep_s)
        self.connect_retries = max(1, int(connect_retries))
        self.connect_retry_s = float(connect_retry_s)
        self._resets_left = self.unstick_resets
        self._last_point: tuple[float, float, float] | None = None
        # Radio (mm al eje) del punto que no cupo. Más adentro no se vuelve a intentar.
        self._radio_minimo: float | None = None
        self._clock = clock
        self._sleep = sleep
        self._pace_due: float | None = None
        self._pace_target: tuple[float, float, float] | None = None
        self._sent = 0
        self._total = 0
        self._motion = self._empty_motion()
        self._progress_total = 1.0
        self._progress_done = 0.0
        self._on_progress: ProgressCallback | None = None
        self.host = host
        self.user = user
        self.tool = tool
        self.z_draw = z_draw
        self.z_travel = z_travel
        self.r = r
        self.speed_factor = speed_factor
        self.speed_travel = min(100, max(1, speed_factor * 2))
        self.origin_x = origin_x
        self.origin_y = origin_y
        # El origen es el centro del papel: la altura del recorte cambia con
        # cada foto y la esquina obligaría a recalcularla en cada retrato.
        self._paper_w = 0.0
        self._paper_h = 0.0
        self.x_sign = _axis_sign(x_sign, "ROBOT_X_SIGN")
        self.y_sign = _axis_sign(y_sign, "ROBOT_Y_SIGN")
        self.dry_run = dry_run
        self.cp_draw = cp_draw
        self.r_far = r_far
        self.far_x = far_x
        self.far_y = far_y
        # Milímetros que bajó el papel desde que se enseñaron las esquinas.
        self.paper_drop_mm = 0.0
        # Hoja enseñada con tres esquinas. Sin ella se usa el centro y los
        # signos del `.env` (primer arranque, antes de calibrar).
        self.frame: Frame | None = None
        self.lift_mm = float(lift_mm)
        self.margin_mm = float(margin_mm)
        self.sheet = sheet_ops.DEFAULT
        # (escala, u0, v0) del dibujo en curso dentro de la hoja.
        self._fit = (1.0, 0.0, 0.0)
        if frame is not None:
            self.set_frame(frame, lift_mm, margin_mm)
        self.commands: list[str] = []
        self._ready = False
        self._cancel = False
        # User() y Tool() ya se mandaron en este socket. El sondeo no puede
        # leer la pose en otro sistema que el movimiento.
        self._coords_set = False
        self.j4_fixed = float(j4_fixed)
        # "j1+j4" (documentación Dobot) o "j4" si al conectar R resulta ser J4.
        self.r_model = "j1+j4"
        # Lector del puerto 30004: pose y modo cada 8 ms sin preguntar. Solo
        # vive mientras hay socket real; en seco o con enlace de mentira no
        # hay nada que escuchar.
        self._feedback: feedback_ops.FeedbackReader | None = None
        self.feedback_pose = bool(feedback_pose)
        # El MG400 acepta un solo cliente. Dos consultas a la vez no pueden abrir dos sockets.
        self._io = asyncio.Lock()
        # El dashboard del MG400 atiende una orden a la vez y contesta por el
        # mismo socket. Si dos peticiones escriben a la vez, las respuestas se
        # cruzan y el controlador corta la conexión (WinError 10053 en sendall).
        # Todo lo que hable con el dashboard pasa por este candado.
        self._wire = asyncio.Lock()
        # El puerto de movimiento (30003) es otro socket: sus órdenes no tienen
        # por qué esperar al sondeo de estado. Antes pasaban por `_wire` y un
        # jog podía quedar en cola detrás de los 4 comandos del poll.
        self._move_wire = asyncio.Lock()
        # Velocidad con la que ya quedó preparado el enlace (ClearError +
        # Continue + SpeedFactor). Repetirla en cada jog/paso costaba 4 viajes
        # TCP por acción; si no cambió nada, se salta.
        self._prepared_rate: int | None = None

    @staticmethod
    def _empty_motion() -> dict[str, float | int]:
        return {
            "draw_s": 0.0,
            "air_s": 0.0,
            "queue_s": 0.0,
            "skipped_orders": 0,
            "pose_reads": 0,
            "pose_streamed": 0,
            "pose_s": 0.0,
            "pose_max_s": 0.0,
            "long_waits": 0,
            "long_wait_s": 0.0,
            "timeouts": 0,
        }

    def _mm_s(self, speed: float) -> float:
        """SpeedL en porcentaje → mm/s, con la velocidad global aplicada."""
        return float(speed) * self.global_speed / MEASURED_GLOBAL_PERCENT

    def _acc(self) -> float:
        return self.acc_mm_s2 * self.global_speed / MEASURED_GLOBAL_PERCENT

    def _streamed_pose(self) -> tuple[float, float, float, float] | None:
        """Pose del 30004, sin viaje por la red. None: hay que preguntarla.

        El paquete viene en las coordenadas base, así que con otro usuario u
        otra herramienta no coincide con los puntos que se mandan.
        """
        reader = self._feedback
        if not self.feedback_pose or reader is None or self.user or self.tool:
            return None
        return reader.pose(FEEDBACK_POSE_MAX_AGE_S)

    async def _timed_pose(self, pose_fn: Callable[[], tuple]) -> tuple:
        streamed = self._streamed_pose()
        if streamed is not None:
            # Preguntar la pose en cada orden costaba otro viaje igual al del
            # MovL: el envío iba a la mitad y la cola se vaciaba en las curvas.
            self._motion["pose_streamed"] = int(self._motion["pose_streamed"]) + 1
            return streamed
        started = time.monotonic()
        try:
            return await asyncio.to_thread(pose_fn)
        finally:
            spent = time.monotonic() - started
            self._motion["pose_reads"] = int(self._motion["pose_reads"]) + 1
            self._motion["pose_s"] = float(self._motion["pose_s"]) + spent
            self._motion["pose_max_s"] = max(float(self._motion["pose_max_s"]), spent)

    @property
    def motion_stats(self) -> dict[str, float | int]:
        """Costes del último trabajo, para distinguir tinta, levantadas y cola."""
        return dict(self._motion)

    async def _record_progress(self, amount_mm: float, segment: Segment | None) -> None:
        """Publica solo tinta cuyo MovL ya confirmó el controlador."""
        if amount_mm <= 0 or segment is None or self._on_progress is None:
            return
        self._progress_done = min(self._progress_total, self._progress_done + amount_mm)
        await self._on_progress(self._progress_done / self._progress_total, segment)

    @classmethod
    def from_env(cls) -> MG400Client:
        """Arma el cliente con la IP del robot y las alturas medidas en la cabina."""
        from app.robot.mg400 import MG400Error

        dry_run = _setting("ROBOT_DRY_RUN").lower() in {"1", "true", "yes"}

        def required(name: str) -> float:
            raw = _setting(name)
            if not raw:
                if dry_run:
                    return 0.0
                raise MG400Error(f"falta {name}")
            return float(raw)

        def optional_int(name: str, default: int) -> int:
            raw = _setting(name)
            return default if not raw else int(raw)

        def optional_float(name: str, default: float) -> float:
            raw = _setting(name)
            return default if not raw else float(raw)

        def optional_float_or_none(name: str) -> float | None:
            raw = _setting(name)
            return None if not raw else float(raw)

        r_far = optional_float_or_none("ROBOT_R_FAR")
        far_x = optional_float_or_none("ROBOT_FAR_X")
        far_y = optional_float_or_none("ROBOT_FAR_Y")
        if len([item for item in (r_far, far_x, far_y) if item is not None]) not in (0, 3):
            raise MG400Error("ROBOT_R_FAR, ROBOT_FAR_X y ROBOT_FAR_Y van juntos")

        return cls(
            host=_setting("ROBOT_HOST", "192.168.10.55"),
            user=optional_int("ROBOT_USER", 0),
            tool=optional_int("ROBOT_TOOL", 0),
            z_draw=required("ROBOT_Z_DRAW"),
            z_travel=required("ROBOT_Z_TRAVEL"),
            r=optional_float("ROBOT_R", 0.0),
            speed_factor=optional_int("ROBOT_SPEED_FACTOR", 20),
            origin_x=optional_float("ROBOT_ORIGIN_X", 0.0),
            origin_y=optional_float("ROBOT_ORIGIN_Y", 0.0),
            x_sign=optional_int("ROBOT_X_SIGN", -1),
            y_sign=optional_int("ROBOT_Y_SIGN", -1),
            dry_run=dry_run,
            cp_draw=optional_int("ROBOT_CP_DRAW", 100),
            acc_mm_s2=optional_float("ROBOT_ACC_MM_S2", DEFAULT_ACC_MM_S2),
            pipeline=optional_int("ROBOT_PIPELINE", DEFAULT_PIPELINE),
            min_step_mm=optional_float("ROBOT_STEP_MM", DEFAULT_MIN_STEP_MM),
            join_gap_mm=optional_float("ROBOT_JOIN_MM", DEFAULT_JOIN_GAP_MM),
            r_far=r_far,
            far_x=far_x,
            far_y=far_y,
            move_timeout_s=optional_float("ROBOT_MOVE_TIMEOUT_S", 60.0),
            global_speed=optional_int("ROBOT_GLOBAL_SPEED", GLOBAL_SPEED_PERCENT),
            feedback_pose=optional_int("ROBOT_FEEDBACK_POSE", 1) != 0,
        )

    def set_frame(self, frame: Frame | None, lift_mm: float, margin_mm: float) -> None:
        """Cambia la hoja enseñada. Z de dibujo y de viaje pasan a salir del plano de la hoja."""
        self.frame = frame
        self.lift_mm = float(lift_mm)
        self.margin_mm = float(margin_mm)
        if frame is not None:
            # Con hoja, z_draw y z_travel solo distinguen lápiz abajo de lápiz
            # arriba; la altura real de cada punto sale de `_map`.
            self.z_draw = frame.tl.z
            # Con más hojas que al enseñar, el papel quedó más arriba.
            self.z_travel = frame.tl.z + self.lift_mm + max(0.0, -self.paper_drop_mm)
            self.r = frame.tl.r

    def set_paper_drop(self, drop_mm: float) -> None:
        """Baja (o sube, si es negativo) el plano de la hoja sin tocar las esquinas."""
        self.paper_drop_mm = float(drop_mm)
        self.set_frame(self.frame, self.lift_mm, self.margin_mm)

    async def ensure(self) -> None:
        """Deja un socket abierto para leer el estado, sin reconfigurar el robot.

        El sondeo del panel pasa por aquí. `connect` limpia alarmas y fija la
        velocidad, y hacerlo en cada reconexión del sondeo es lo que tumba el
        enlace cada pocos segundos. User y Tool se intentan una vez; si el
        controlador los rechaza, el socket sigue abierto. La pose de una
        esquina pasa por `connect`, que sí los deja puestos.
        """
        if self._link is None:
            async with self._io:
                if self._link is None:
                    await self._open_socket()
                    self._coords_set = False
        if not self._coords_set:
            # Un fallo aquí no puede cerrar el socket: si no, el sondeo
            # reconecta cada 800 ms. Tomar una esquina pasa por `connect`,
            # que sí deja User y Tool puestos.
            self._coords_set = True
            if await self._dashboard(f"User({int(self.user)})", required=False):
                await self._dashboard(f"Tool({int(self.tool)})", required=False)

    async def aligned_pose(self) -> dict[str, float]:
        """X, Y, Z, R y J4 en el usuario y la herramienta de la cabina."""
        from app.robot.mg400 import MG400Error

        await self.connect()
        pose = await self._read_pose()
        if pose is None:
            raise MG400Error("no se pudo leer la pose")
        angles = await self._read_angles()
        j4 = float(angles[3]) if angles is not None and len(angles) >= 4 else float(self.j4_fixed)
        return {"x": pose[0], "y": pose[1], "z": pose[2], "r": pose[3], "j4": j4}

    async def connect(self) -> None:
        if self._ready and self._link is not None:
            return
        async with self._io:
            if self._ready and self._link is not None:
                return
            for intento in range(1, self.connect_retries + 1):
                try:
                    await self._abrir()
                    return
                except Exception as exc:
                    # El controlador cierra los sockets que pasan un rato sin
                    # uso: entre la foto y el boceto hay diez o quince segundos
                    # y el primer comando llega a un socket muerto. Se abre
                    # otro en vez de dar el trabajo por perdido.
                    self._close_link()
                    if intento >= self.connect_retries:
                        raise
                    logger.warning(
                        "la conexion no contesto (%s); abro otra (%d/%d)",
                        exc,
                        intento,
                        self.connect_retries,
                    )
                    await self._sleep(self.connect_retry_s)

    async def _open_socket(self) -> None:
        if self._link is not None:
            return
        if self._stage_link is not None:
            self._link = self._stage_link
        elif self.dry_run:
            logger.info("modo seco: no se abre socket")
            self._link = _DryLink()
        else:
            from app.robot.mg400 import MG400Link

            self._link = await asyncio.to_thread(
                MG400Link, self.host, move_timeout_s=self.move_timeout_s
            )
            self._start_feedback()

    def _start_feedback(self) -> None:
        """Escucha el 30004 en segundo plano. Si no hay robot, calla y reintenta solo."""
        if self._feedback is not None:
            return
        self._feedback = feedback_ops.FeedbackReader(self.host)
        self._feedback.start()

    def feedback_status(self) -> dict | None:
        """Último paquete del 30004 si está fresco. None: usar el sondeo clásico."""
        reader = self._feedback
        if reader is None:
            return None
        return reader.snapshot()

    async def _abrir(self) -> None:
        await self._open_socket()
        # El global se queda en 100: la velocidad del trazo va en SpeedL.
        # El caché evita repetir este prepare en cada jog con la misma cifra.
        await asyncio.to_thread(self._link.prepare, self.global_speed)  # type: ignore[attr-defined]
        self._prepared_rate = int(self.global_speed)
        await self._dashboard(f"User({int(self.user)})")
        await self._dashboard(f"Tool({int(self.tool)})")
        self._coords_set = True
        await self._dashboard(f"CP({_blend(self.cp_draw)})")
        await self._measure_r_model()
        self._ready = True

    def set_j4(self, value: float) -> float:
        """Ángulo de muñeca de toda la hoja. Los MovL siguientes lo conservan."""
        self.j4_fixed = min(PAD_J4_LIMIT, max(-PAD_J4_LIMIT, float(value)))
        return self.j4_fixed

    def r_for(self, x: float, y: float) -> float:
        """R cartesiana que deja J4 en `j4_fixed` con la base apuntando a (x, y)."""
        return self.r_holding(x, y, self.j4_fixed)

    def r_holding(self, x: float, y: float, j4: float) -> float:
        """R que deja la muñeca en `j4` grados, no necesariamente en -50."""
        if self.r_model == "j4":
            return _nonzero(j4)
        return _nonzero(math.degrees(math.atan2(y, x)) + j4)

    def clear_pad_j4(self) -> None:
        """El dibujo, J4 a -50 y soltar el arrastre olvidan el ángulo del control."""
        self.pad_j4 = None
        self._pad_factor_set = False
        self._pad_target = None
        self._pad_due = None

    async def pad_nudge(
        self,
        x: float,
        y: float,
        z: float,
        j4: float,
        speed: int,
        *,
        mm: float | None = None,
    ) -> str | None:
        """Un paso cartesiano del control. None si la palanca está quieta.

        X, Y y Z van en el mismo MovL. La R conserva `pad_j4` (o -50 si la
        palanca derecha todavía no se movió). No usa `_movl`: ese ignora la R.
        """
        from app.robot.mg400 import MG400Error

        deltas = pad_deltas(x, y, z, j4, speed, mm=mm)
        if deltas is None:
            return None
        dx, dy, dz, dj4 = deltas
        await self.ensure()
        # La cruceta y el primer envío de un gesto leen la pose. Los siguientes
        # salen del último punto mandado: volver a leer dejaba el paso en 4 mm
        # reales, porque la pose iba detrás del brazo.
        if self._pad_target is None or mm is not None:
            pose = await self._read_pose()
            if pose is None:
                raise MG400Error("no se pudo leer la pose del control")
            base = (pose[0], pose[1], pose[2])
        else:
            base = self._pad_target
        if math.hypot(base[0], base[1]) < PAD_POSE_MIN_MM:
            # Tras una alarma el controlador a veces contesta 0,0,0. Mandar eso
            # no mueve el brazo y cierra el puerto.
            self._pad_target = None
            self._pad_due = None
            logger.warning(
                "pose %.1f,%.1f no es del brazo; no mando el movimiento",
                base[0],
                base[1],
            )
            await self._sleep(0.2)
            return None
        previous = self.pad_j4
        if dj4 != 0 and self.pad_j4 is None:
            angles = await self._read_angles()
            self.pad_j4 = angles[3] if angles is not None else self.j4_fixed
        if dj4 != 0 and self.pad_j4 is not None:
            self.pad_j4 = min(PAD_J4_LIMIT, max(-PAD_J4_LIMIT, self.pad_j4 + dj4))
        if dx == 0 and dy == 0 and dz == 0 and self.pad_j4 == previous:
            return None
        length = (dx * dx + dy * dy + dz * dz) ** 0.5
        if length > 0 and self._pad_due is not None:
            espera = self._pad_due - PAD_LEAD_S - time.monotonic()
            if espera > 0:
                await self._sleep(espera)
        held = self.j4_fixed if self.pad_j4 is None else self.pad_j4
        if dx != 0 or dy != 0:
            recorte = _recorte_alcance(base[0], base[1], base[0] + dx, base[1] + dy)
            if recorte is None:
                if dz == 0 and self.pad_j4 == previous:
                    await self._sleep(0.1)
                    return None
                recorte = (base[0], base[1])
            target_x = _nonzero(recorte[0])
            target_y = _nonzero(recorte[1])
        else:
            target_x = _nonzero(base[0])
            target_y = _nonzero(base[1])
        target_z = _nonzero(base[2] + dz)
        recorrido = math.hypot(target_x - base[0], target_y - base[1], target_z - base[2])
        if recorrido < 0.5 and self.pad_j4 == previous:
            await self._sleep(0.1)
            return None
        rotation = self.r_holding(target_x, target_y, held)
        if not self._pad_factor_set:
            # El slider va solo en SpeedL. Si el global no es 100, se multiplican.
            await self._dash(f"SpeedFactor({GLOBAL_SPEED_PERCENT})")
            self._pad_factor_set = True
        rate = min(100, max(1, int(speed)))
        command = (
            f"MovL({target_x:.3f},{target_y:.3f},{target_z:.3f},{rotation:.3f},"
            f"SpeedL={rate},AccL=100,CP=100)"
        )
        try:
            await self._move(command)
        except Exception:
            self._pad_target = None
            self._pad_due = None
            raise
        if mm is not None:
            self._pad_target = None
            self._pad_due = None
        else:
            self._pad_target = (target_x, target_y, target_z)
            if recorrido > 0:
                ahora = time.monotonic()
                ritmo = PAD_SPEED_MM_S * rate / 100.0
                self._pad_due = max(ahora, self._pad_due or 0.0) + recorrido / ritmo
        return command

    async def pad_stop(self) -> tuple[int, str]:
        """Frena el paso del control. No devuelve J4 a -50: el ángulo se queda."""
        self._pad_factor_set = False
        self._pad_target = None
        self._pad_due = None
        return await self.ask("Stop()", move=True)

    async def _hold_gap(self) -> float | None:
        """Lo que le falta a la punta para el último destino. El giro cuenta como mm."""
        pose = self._streamed_pose() or await self._read_pose()
        if pose is None or self._hold_target is None:
            return None
        x, y, z = self._hold_target
        giro = abs(_wrap(pose[3] - self.r_for(x, y)))
        return max(math.dist(pose[:3], self._hold_target), giro)

    async def hold_step(self, axis: str, speed: float, gesture: int) -> str | None:
        """Un tramo corto del modo Continuo. None si ya se soltó o no hay a dónde ir.

        `speed` va en mm/s. `gesture` distingue cada vez que
        se aprieta: una orden que llega después de soltar no mueve el brazo.
        """
        from app.robot.mg400 import MG400Error

        index, sign = HOLD_AXES[axis]
        rate = min(HOLD_SPEED_MAX, max(1.0, float(speed)))
        if axis == "Z-":
            rate = min(rate, HOLD_LOWER_MAX)
        if gesture == self._hold_dead:
            return None
        if gesture != self._hold_id:
            self._hold_id = gesture
            self._hold_target = None
            self.clear_pad_j4()
            await self.prepare_motion(HOLD_FACTOR)
            # El mando deja el global en 100 sin avisar al caché de prepare.
            await self._dash(f"SpeedFactor({HOLD_FACTOR})")
            pose = await self._read_pose()
            if pose is None or math.hypot(pose[0], pose[1]) < PAD_POSE_MIN_MM:
                self._hold_id = None
                raise MG400Error("no se pudo leer la posición de la punta")
            self._hold_target = (pose[0], pose[1], pose[2])
            self._hold_due = 0.0
        else:
            limit = time.monotonic() + HOLD_STUCK_S
            closest = math.inf
            while gesture != self._hold_dead:
                gap = await self._hold_gap()
                now = time.monotonic()
                if gap is not None and gap < closest - 0.05:
                    closest = gap
                    limit = now + HOLD_STUCK_S
                if gap is not None and gap <= rate * HOLD_LEAD_S and now >= self._hold_due:
                    break
                if now > limit:
                    self._hold_id = None
                    # La siguiente vez vuelve a limpiar la alarma y a reanudar la cola.
                    self._prepared_rate = None
                    raise MG400Error("el brazo dejó de avanzar: puede ser un límite o una alarma")
                await asyncio.sleep(0.01)
        base = self._hold_target
        if gesture == self._hold_dead or base is None:
            return None
        size = sign * rate * HOLD_STEP_S
        target = list(base)
        target[index] += size
        if index < 2:
            inside = _hold_reach(base[0], base[1], target[0], target[1])
            if inside is None:
                await asyncio.sleep(0.1)
                return None
            target[0], target[1] = inside
        # Un poco más rápido que el paso pedido: el ritmo lo pone la espera.
        percent = math.ceil(rate * 1.25 / (PAD_SPEED_MM_S * HOLD_FACTOR / 100.0) * 100.0)
        x, y, z = (_nonzero(value) for value in target)
        command = self._movl(x, y, z, 0.0, percent, 100)
        self._hold_target = (x, y, z)
        self._hold_due = max(self._hold_due, time.monotonic()) + abs(size) / rate
        try:
            await self._move(command)
        except Exception:
            self._hold_id = None
            self._prepared_rate = None
            raise
        return command

    async def hold_stop(self, gesture: int) -> None:
        """Suelta el gesto y espera a que la punta quede quieta."""
        self._hold_dead = gesture
        if self._hold_id == gesture:
            limit = time.monotonic() + 1.5
            while time.monotonic() < limit:
                gap = await self._hold_gap()
                if gap is None or gap < 0.05:
                    break
                await asyncio.sleep(0.03)

    async def _dash(self, command: str) -> None:
        if getattr(self._link, "dashboard", None) is None:
            return
        try:
            async with self._wire:
                await asyncio.to_thread(self._link.dashboard, command)  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001 - si no responde, el movimiento sigue
            logger.warning("%s no respondió", command, exc_info=True)

    async def _read_angles(self) -> list[float] | None:
        angles = getattr(self._link, "angles", None)
        if angles is None:
            return None
        try:
            async with self._wire:
                values = [float(value) for value in await asyncio.to_thread(angles)]
        except Exception:  # noqa: BLE001 - sin lectura no se corrige
            return None
        return values if len(values) >= 4 else None

    async def _read_pose(self) -> tuple[float, float, float, float] | None:
        pose = getattr(self._link, "pose", None)
        if pose is None:
            return None
        try:
            values = tuple(float(value) for value in await asyncio.to_thread(pose))
        except Exception:  # noqa: BLE001
            return None
        return values[:4] if len(values) >= 4 else None  # type: ignore[return-value]

    async def _measure_r_model(self) -> None:
        """Comprueba con el brazo real si R = J1 + J4 o R = J4."""
        angles = await self._read_angles()
        pose = await self._read_pose()
        if angles is None or pose is None:
            return
        j1, j4, r = angles[0], angles[3], pose[3]
        suma = abs(_wrap(r - (j1 + j4)))
        solo = abs(_wrap(r - j4))
        if abs(j1) < 2.0:
            logger.info("J1 %.1f: no distingue el modelo de R; sigo con %s", j1, self.r_model)
        elif suma <= 1.0:
            self.r_model = "j1+j4"
        elif solo <= 1.0:
            self.r_model = "j4"
        else:
            logger.warning(
                "R %.2f no cuadra con J1 %.2f + J4 %.2f ni con J4; sigo con %s",
                r,
                j1,
                j4,
                self.r_model,
            )
        logger.info("modelo de R: %s (J4 fijo en %.1f)", self.r_model, self.j4_fixed)

    def movl_command(self, x: float, y: float, z: float, speed: int) -> str:
        """MovL suelto (pasos del panel) con J4 fija."""
        return self._movl(_nonzero(x), _nonzero(y), _nonzero(z), 0.0, speed, 0)

    async def ensure_j4(self, *, lift: bool = True) -> bool:
        """Devuelve J4 a `j4_fixed` si algo la giró. True si tuvo que corregir.

        Con `lift` sube el lápiz a la vez, para no girar la punta sobre el
        papel. Sin él (tras un jog o al soltar el arrastre) corrige en el sitio,
        y así la pose que se guarda como esquina ya tiene J4 en su valor.
        """
        angles = await self._read_angles()
        if angles is None or abs(_wrap(angles[3] - self.j4_fixed)) <= J4_TOLERANCE_DEG:
            return False
        logger.warning("J4 está en %.2f; la devuelvo a %.1f", angles[3], self.j4_fixed)
        pose = await self._read_pose()
        if pose is not None:
            # Un MovL con el R calculado ya deja J4 en su sitio.
            z = max(pose[2], self.z_travel) if lift else pose[2]
            await self._move(self._movl(pose[0], pose[1], z, 0.0, self.speed_travel, 0))
            await self._wait_arrival(pose[0], pose[1], 0.0, self.speed_travel)
            angles = await self._read_angles()
            if angles is None or abs(_wrap(angles[3] - self.j4_fixed)) <= J4_TOLERANCE_DEG:
                return True
        await self._move(
            "JointMovJ({:.3f},{:.3f},{:.3f},{:.3f})".format(
                _nonzero(angles[0]), _nonzero(angles[1]), _nonzero(angles[2]), _nonzero(self.j4_fixed)
            )
        )
        return True

    async def mark_area(self, width_mm: float | None = None, height_mm: float | None = None) -> None:
        """Recorre un rectángulo con el lápiz arriba, centrado en la hoja enseñada.

        Sin medidas, el rectángulo es el de las esquinas. Con medidas, es el de
        una hoja estándar (A5, A4…) para ver ese tamaño sobre la mesa.
        """
        from app.robot.mg400 import MG400Error

        if self.frame is None:
            raise MG400Error("primero enseña las tres esquinas de la hoja")
        sheet_w = self.frame.width if width_mm is None else float(width_mm)
        sheet_h = self.frame.height if height_mm is None else float(height_mm)
        await self.connect()
        self._sent = 0
        self._pace_due = None
        self._pace_target = None
        self._last_point = None
        self._radio_minimo = None
        self._pending = []
        self._reconnects_left = self.reconnects
        self._fit = (1.0, 0.0, 0.0)
        await self.ensure_j4()
        u0 = (self.frame.width - sheet_w) / 2
        v0 = (self.frame.height - sheet_h) / 2
        corners = [
            (self.frame.width / 2, self.frame.height / 2),
            (u0, v0),
            (u0 + sheet_w, v0),
            (u0 + sheet_w, v0 + sheet_h),
            (u0, v0 + sheet_h),
            (u0, v0),
        ]
        logger.info("marco el area de la hoja: %.0f x %.0f mm", sheet_w, sheet_h)
        for x, y in corners:
            await self._goto(x, y, self.z_travel, self.speed_travel, 0)
        await self._drain()

    async def cancel(self) -> None:
        """Corta el dibujo: la pausa va por el dashboard, así no se cruza con el MovL."""
        self._cancel = True
        # La cola cambia de estado: el próximo movimiento manual prepara de nuevo.
        self._prepared_rate = None
        link = self._link
        dashboard = getattr(link, "dashboard", None)
        if dashboard is None:
            return
        try:
            async with self._wire:
                await asyncio.to_thread(dashboard, "Pause()")
        except Exception:
            logger.warning("pausa al cancelar no respondió", exc_info=True)

    async def finish_cancel(self) -> None:
        """Vacía la cola, sale de la pausa y levanta el lápiz donde se quedó."""
        self._prepared_rate = None
        link = self._link
        if link is not None:
            move = getattr(link, "move", None)
            dashboard = getattr(link, "dashboard", None)
            if move is not None:
                try:
                    await asyncio.to_thread(move, "Stop()")
                except Exception:
                    logger.warning("Stop() al cancelar no respondió", exc_info=True)
            if dashboard is not None:
                try:
                    async with self._wire:
                        await asyncio.to_thread(dashboard, "Continue()")
                except Exception:
                    logger.warning("Continue() al cancelar no respondió", exc_info=True)
            pose = getattr(link, "pose", None)
            if move is not None and pose is not None:
                try:
                    actual = await asyncio.to_thread(pose)
                    await asyncio.to_thread(
                        move,
                        self._movl(
                            float(actual[0]),
                            float(actual[1]),
                            self.z_travel,
                            self.r,
                            self.speed_travel,
                            0,
                        ),
                    )
                except Exception:
                    logger.warning("no se pudo levantar el lápiz al cancelar", exc_info=True)
        self._pending = []
        self._cancel = False

    async def _set_global_speed(self) -> None:
        """El joystick deja su propio SpeedFactor; el dibujo vuelve al global."""
        if getattr(self._link, "dashboard", None) is None:
            return
        try:
            async with self._wire:
                await asyncio.to_thread(
                    self._link.dashboard,  # type: ignore[union-attr]
                    f"SpeedFactor({self.global_speed})",
                )
            self._prepared_rate = int(self.global_speed)
        except Exception:  # noqa: BLE001 - si no responde, se dibuja a la velocidad que haya
            logger.warning("SpeedFactor(%d) no respondió", self.global_speed, exc_info=True)

    async def draw(
        self,
        trajectory: Trajectory,
        on_progress: ProgressCallback,
        *,
        sheet_mm: bool = False,
    ) -> None:
        self._validate(trajectory)
        await self.connect()
        self._sent = 0
        self._pace_due = None
        self._pace_target = None
        self._motion = self._empty_motion()
        self._progress_total = trajectory.draw_length or 1.0
        self._progress_done = 0.0
        self._on_progress = on_progress
        self._resets_left = self.unstick_resets
        self._last_point = None
        self._radio_minimo = None
        self._pending = []
        self._queue_end = None
        self._queue_idle = False
        self._travels = 0
        self.clear_pad_j4()
        await self._set_global_speed()
        self._paper_w = trajectory.width_mm
        self._paper_h = trajectory.height_mm
        if sheet_mm:
            # Los puntos ya están en milímetros de la hoja enseñada.
            self._fit = (1.0, 0.0, 0.0)
        elif self.frame is not None:
            self._fit = frame_ops.fit(
                self.frame, trajectory.width_mm, trajectory.height_mm, self.margin_mm
            )
            logger.info(
                "retrato %.0f x %.0f mm en hoja %.0f x %.0f (escala %.2f)",
                trajectory.width_mm * self._fit[0],
                trajectory.height_mm * self._fit[0],
                self.frame.width,
                self.frame.height,
                self._fit[0],
            )
        self._reconnects_left = self.reconnects
        self._progress_segment = None
        self._arm_points = []
        self._arm_cursor = 0
        self._along = 0.0
        self._published = -1.0
        self._tip_landed = False
        self._arm_total = 1.0
        await self.ensure_j4()
        self._arm_points = self._sheet_path(trajectory)
        self._arm_total = self._arm_points[-1][2] if self._arm_points else 1.0
        self._total = sum(len(segment.moves or segment.points) for segment in trajectory.segments)
        logger.info(
            "dibujo: %d segmentos, ~%d ordenes, %.0f mm con lapiz abajo",
            len(trajectory.segments),
            self._total,
            trajectory.draw_length,
        )
        pen_down = False
        held: list[float] | None = None

        try:
            for segment in trajectory.segments:
                if self._cancel:
                    raise DrawCancelled()
                points = segment.points
                if not points:
                    continue
                self._progress_segment = segment
                if segment.type == "travel":
                    phase_started = self._clock()
                    pen_down, held = await self._travel(points, held, pen_down)
                    self._motion["air_s"] = float(self._motion["air_s"]) + (
                        self._clock() - phase_started
                    )
                    self._travels += 1
                    if not pen_down and self._travels % J4_CHECK_EVERY == 0:
                        # Lápiz arriba y con la cola vacía: momento seguro para
                        # devolver J4 si un empujón la giró.
                        await self._drain()
                        await self.ensure_j4()
                else:
                    phase_started = self._clock()
                    pen_down, held = await self._draw_segment(
                        points, held, pen_down, segment.moves
                    )
                    self._motion["draw_s"] = float(self._motion["draw_s"]) + (
                        self._clock() - phase_started
                    )

            if self._cancel:
                raise DrawCancelled()
            if pen_down and held is not None:
                await self._goto(held[0], held[1], self.z_travel,  self.speed_factor, 0)
            await self._drain()
            if self._cancel:
                raise DrawCancelled()
            if await self._wait_tip():
                remaining = max(0.0, self._progress_total - self._progress_done)
                await self._record_progress(remaining, self._progress_segment)
        finally:
            self._on_progress = None

    async def _draw_segment(
        self,
        points: list[list[float]],
        held: list[float] | None,
        pen_down: bool,
        moves: list[dict] | None = None,
    ) -> tuple[bool, list[float]]:
        start = points[0]
        cerca = (
            pen_down
            and held is not None
            and self.join_gap_mm > 0
            and _distance(held, start) <= self.join_gap_mm
            and not _near(held, start)
        )
        if cerca:
            # El conector se dibuja: cuesta ~0.5 s y ahorra los ~3 s de subir,
            # trasladar y volver a bajar el lápiz.
            if await self._goto(start[0], start[1], self.z_draw,  self.speed_factor, self.cp_draw):
                held = start
        else:
            if pen_down and held is not None and not _near(held, start):
                if await self._goto(held[0], held[1], self.z_travel, self.speed_factor, 0, queued=True):
                    pen_down = False
            if held is None or not _near(held, start):
                if await self._goto(start[0], start[1], self.z_travel, self.speed_travel, 0, queued=True):
                    held = start
            # Bajar sí espera: el lápiz no toca el papel hasta que el brazo
            # terminó de subir y viajar.
            if not pen_down:
                if await self._goto(start[0], start[1], self.z_draw,  self.speed_factor, 0):
                    pen_down = True
                    held = start
        if moves:
            held = await self._draw_moves(moves, start, held)
            return pen_down, held if held is not None else start
        for point in points[1:]:
            # Solo se elimina ruido submilimétrico. Los vértices útiles ya
            # salen simplificados de la trayectoria y preservan los detalles
            # que ve el visitante.
            if held is not None and _distance(held, point) < self.min_step_mm and point is not points[-1]:
                continue
            progress_mm = _distance(held, point) if held is not None else 0.0
            if await self._goto(
                point[0],
                point[1],
                self.z_draw,
                self.speed_factor,
                self.cp_draw,
                progress_mm=progress_mm,
                progress_segment=self._progress_segment,
            ):
                held = point
        if held is not None and _distance(held, points[-1]) > 1e-6:
            progress_mm = _distance(held, points[-1])
            if await self._goto(
                points[-1][0],
                points[-1][1],
                self.z_draw,
                self.speed_factor,
                self.cp_draw,
                progress_mm=progress_mm,
                progress_segment=self._progress_segment,
            ):
                held = points[-1]
        return pen_down, held if held is not None else start

    async def _draw_moves(
        self, moves: list[dict], start: list[float], held: list[float] | None
    ) -> list[float] | None:
        """Manda las rectas y arcos que ya calculó el planificador."""
        expected = start
        for move in moves:
            end, via = move["to"], move.get("via")
            # `Arc` sale de donde esté el brazo. Si el punto anterior no cupo,
            # el arco sería otro: se sustituye por rectas.
            fits = via is not None and held is not None and _near(held, expected)
            if fits:
                via_x, via_y, _z, _r = self._map(via[0], via[1], self.z_draw)
                fits = not self._mas_adentro(via_x, via_y)
            stops = [(end, via)] if via is None or fits else [(via, None), (end, None)]
            for point, middle in stops:
                if held is None:
                    progress_mm = 0.0
                elif middle is None:
                    progress_mm = _distance(held, point)
                else:
                    progress_mm = arc_length(held, middle, point)
                if await self._goto(
                    point[0],
                    point[1],
                    self.z_draw,
                    self.speed_factor,
                    self.cp_draw,
                    progress_mm=progress_mm,
                    progress_segment=self._progress_segment,
                    via=middle,
                ):
                    held = point
            expected = end
        return held

    async def _travel(
        self,
        points: list[list[float]],
        held: list[float] | None,
        pen_down: bool,
    ) -> tuple[bool, list[float]]:
        if pen_down and held is not None:
            corto = (
                self.join_gap_mm > 0
                and bool(points)
                and _distance(held, points[-1]) <= self.join_gap_mm
            )
            if corto:
                # El trazo siguiente empieza pegado: se dibuja el conector en
                # vez de subir el lápiz y vaciar la cola (~3 s por cambio).
                for point in points:
                    if held is not None and _near(held, point):
                        continue
                    if await self._goto(point[0], point[1], self.z_draw,  self.speed_factor, self.cp_draw):
                        held = point
                return pen_down, held if held is not None else points[-1]
            if await self._goto(held[0], held[1], self.z_travel, self.speed_factor, 0, queued=True):
                pen_down = False
        for point in points:
            if held is not None and _near(held, point):
                continue
            if await self._goto(point[0], point[1], self.z_travel, self.speed_travel, 0, queued=True):
                held = point
        return pen_down, held if held is not None else points[-1]

    async def _goto(
        self,
        x: float,
        y: float,
        z: float,
        speed: int,
        cp: int,
        *,
        progress_mm: float = 0.0,
        progress_segment: Segment | None = None,
        queued: bool = False,
        via: list[float] | None = None,
    ) -> bool:
        """Manda el punto. False si quedó fuera del brazo y se saltó para seguir dibujando.

        `queued` encola una orden con CP=0 (subir o viajar) sin esperar su
        llegada: el controlador la ejecuta en orden y frena en ese punto.
        Con `via` la orden es un arco que pasa por ese punto del dibujo.
        """
        if self._cancel:
            raise DrawCancelled()
        robot_x, robot_y, real_z, rotation = self._map(x, y, z)
        if self._mas_adentro(robot_x, robot_y):
            self._motion["skipped_orders"] = int(self._motion["skipped_orders"]) + 1
            self._progress_total = max(1e-6, self._progress_total - progress_mm)
            logger.warning(
                "salto %.1f,%.1f: queda mas cerca del brazo que un punto que no cupo",
                robot_x,
                robot_y,
            )
            return False
        command = self._movl(robot_x, robot_y, real_z, rotation, speed, cp)
        # Con qué repetir la orden si no se sabe si el controlador la tomó.
        # Un MovL repetido no hace nada; un Arc repetido saldría de su propio
        # final y dibujaría otra curva.
        retry = [command]
        target = (robot_x, robot_y, real_z)
        distance = 0.0
        if self._last_point is not None:
            distance = (
                (target[0] - self._last_point[0]) ** 2
                + (target[1] - self._last_point[1]) ** 2
                + (target[2] - self._last_point[2]) ** 2
            ) ** 0.5
        if via is not None:
            middle = self._map(via[0], via[1], z)
            retry = [self._movl(*middle, speed, cp), command]
            command = self._arc(middle, (robot_x, robot_y, real_z, rotation), speed, cp)
            if self._last_point is not None:
                distance = arc_length(self._last_point[:2], middle[:2], target[:2])
        blend = cp == self.cp_draw and z == self.z_draw
        en_vuelo = self.pipeline > 1 and (blend or (queued and cp == 0))
        # Una orden de tinta en vuelo recorta su esquina hacia la siguiente.
        # Si la siguiente sube el lápiz, el final del trazo se pierde: antes
        # de cambiar de altura hay que dejar que el brazo llegue.
        tinta_en_vuelo = any(entry[6] for entry in self._pending)
        if not en_vuelo or (not blend and tinta_en_vuelo):
            queue_started = self._clock()
            await self._drain()
            self._motion["queue_s"] = float(self._motion["queue_s"]) + (
                self._clock() - queue_started
            )
        await self._pace(target, speed, distance if via is not None else None)
        await self._move(command, retry)
        self._queue_end = (robot_x, robot_y)
        self._queue_idle = False
        if en_vuelo:
            self._pending.append(
                (robot_x, robot_y, distance, speed, progress_mm, progress_segment, blend)
            )
            self._last_point = target
            while len(self._pending) >= self.pipeline:
                await self._wait_pending()
        else:
            estado = await self._wait_arrival(robot_x, robot_y, distance, speed)
            if estado == "short":
                # Se movió, pero no llegó: está entrando a la zona pegada al eje.
                # El siguiente punto, más adentro, no se manda.
                self._marcar_borde(robot_x, robot_y)
                limite = await self._en_limite()
                if limite:
                    logger.warning(
                        "el punto %.1f,%.1f queda en el limite del brazo (%s); lo salto y sigo",
                        robot_x,
                        robot_y,
                        limite,
                    )
                    await self._soltar_limite()
                else:
                    logger.warning(
                        "el punto %.1f,%.1f no cupo junto al brazo; no sigo mas adentro",
                        robot_x,
                        robot_y,
                    )
                return False
            if estado == "stuck":
                limite = await self._en_limite()
                if limite:
                    self._marcar_borde(robot_x, robot_y)
                    logger.warning(
                        "el punto %.1f,%.1f queda en el limite del brazo (%s); lo salto y sigo",
                        robot_x,
                        robot_y,
                        limite,
                    )
                    await self._soltar_limite()
                    return False
                if self._resets_left > 0:
                    await self._unstick()
                    for again in retry:
                        await self._move(again)
                    await self._wait_arrival(robot_x, robot_y, distance, speed)
            await self._record_progress(progress_mm, progress_segment)
        self._last_point = target
        return True

    def _sheet_path(self, trajectory: Trajectory) -> list[tuple[float, float, float]]:
        """Vértices en XY del robot, con los milímetros de hoja ya recorridos."""
        points: list[tuple[float, float, float]] = []
        covered = 0.0
        previous: list[float] | None = None
        for segment in trajectory.segments:
            z = self.z_draw if segment.type == "draw" else self.z_travel
            for point in segment.points:
                if previous is not None:
                    covered += (
                        (point[0] - previous[0]) ** 2 + (point[1] - previous[1]) ** 2
                    ) ** 0.5
                robot_x, robot_y, _z, _r = self._map(point[0], point[1], z)
                points.append((robot_x, robot_y, covered))
                previous = point
        return points

    def _note_pose(self, actual: tuple) -> None:
        try:
            self.last_pose = (
                float(actual[0]),
                float(actual[1]),
                float(actual[2]),
                float(actual[3]),
            )
        except (IndexError, TypeError, ValueError):
            pass
        points = getattr(self, "_arm_points", None)
        if not points:
            return
        fraction, cursor = fraction_along(
            points,
            (float(actual[0]), float(actual[1])),
            self._arm_cursor,
            self.arrival_tolerance_mm,
        )
        self._arm_cursor = cursor
        self._along = fraction

    async def _publish_pose(self) -> None:
        """Compatibilidad de la espera de llegada.

        El progreso público se publica desde `_record_progress` cuando cada
        MovL de tinta sale de `_wait_arrival`; la pose no puede recorrer una
        lista que contiene puntos que el brazo ya rechazó por alcance.
        """
        return

    async def _wait_tip(self) -> bool:
        """Espera a la punta en el último punto. Recortar una esquina no cuenta.

        Si no hay pose, o el reloj de una prueba no avanza, no se bloquea el
        envío: ahí no hay un brazo al que seguir.
        """
        if not self.wait_arrival or not self._arm_points:
            self._tip_landed = True
            return True
        pose_fn = getattr(self._link, "pose", None)
        if pose_fn is None:
            self._tip_landed = True
            return True
        # Unos segundos, no el largo del retrato. La cola ya se vació en
        # `_drain`. Esperar path/10 s dejaba el brazo quieto ~2 min y el
        # trabajo moría sin llegar al último vértice (CP recorta la esquina).
        deadline = self._clock() + min(2.0, max(0.2, self.arrival_extra_s))
        while self._clock() < deadline:
            if self._cancel:
                raise DrawCancelled()
            try:
                actual = await asyncio.to_thread(pose_fn)
            except Exception:  # noqa: BLE001 - sin lectura no hay punta que seguir
                self._tip_landed = True
                return True
            self._note_pose(actual)
            await self._publish_pose()
            if self._along >= 1.0:
                self._tip_landed = True
                return True
            before = self._clock()
            await self._sleep(self.arrival_poll_s)
            if self._clock() <= before:
                self._tip_landed = True
                return True
        if self._along < 1.0:
            logger.warning(
                "la punta no calzó el último vértice (avance %.0f%%); el trazo ya se mandó",
                self._along * 100,
            )
        self._tip_landed = True
        return True

    async def _drain(self) -> None:
        """Espera a que se ejecute todo lo que quedó en vuelo."""
        while self._pending:
            await self._wait_pending()

    async def _settle_pending(self) -> None:
        """El brazo ya terminó la cola: todo lo pendiente quedó en el papel."""
        while self._pending:
            entry = self._pending.pop(0)
            await self._record_progress(entry[4], entry[5])

    async def _passed_pending(self) -> int:
        """Cuántas órdenes en vuelo ya quedaron atrás, con una sola lectura.

        Esperar la llegada de la más vieja costaba una lectura por orden; con
        una pose basta ver cuál de las pendientes tiene la punta más cerca.
        """
        pose_fn = getattr(self._link, "pose", None)
        if not self.wait_arrival or pose_fn is None or len(self._pending) < 2:
            return 0
        try:
            actual = await self._timed_pose(pose_fn)
        except Exception:  # noqa: BLE001 - sin lectura se espera la llegada
            return 0
        self._note_pose(actual)
        px, py = float(actual[0]), float(actual[1])
        gaps = [math.hypot(px - entry[0], py - entry[1]) for entry in self._pending]
        nearest = min(range(len(gaps)), key=gaps.__getitem__)
        if nearest == 0 or gaps[0] <= 2 * self.arrival_tolerance_mm:
            return 0
        return nearest

    async def _wait_pending(self) -> None:
        if not self._pending:
            return
        if self._queue_idle:
            await self._settle_pending()
            return
        passed = await self._passed_pending()
        if passed:
            for _ in range(passed):
                entry = self._pending.pop(0)
                await self._record_progress(entry[4], entry[5])
            return
        robot_x, robot_y, distance, speed, progress_mm, progress_segment, _blend = self._pending.pop(0)
        if await self._wait_arrival(robot_x, robot_y, distance, speed) == "short":
            self._marcar_borde(robot_x, robot_y)
            self._progress_total = max(1e-6, self._progress_total - progress_mm)
            return
        await self._record_progress(progress_mm, progress_segment)
        if self._queue_idle:
            await self._settle_pending()

    async def _wait_arrival(
        self,
        robot_x: float,
        robot_y: float,
        distance_mm: float,
        speed: int,
    ) -> str:
        if not self.wait_arrival or getattr(self._link, "pose", None) is None:
            return "ok"
        started = time.monotonic()
        try:
            return await self._await_arrival(robot_x, robot_y, distance_mm, speed)
        finally:
            spent = time.monotonic() - started
            if spent >= LONG_WAIT_S:
                self._motion["long_waits"] = int(self._motion["long_waits"]) + 1
                self._motion["long_wait_s"] = float(self._motion["long_wait_s"]) + spent

    async def _await_arrival(
        self,
        robot_x: float,
        robot_y: float,
        distance_mm: float,
        speed: int,
    ) -> str:
        """Espera a que el brazo llegue antes de mandar la siguiente orden.

        Medido: con flujo continuo de MovL el controlador cierra el socket a
        los 2-3 s. Una orden a la vez, confirmando la pose, aguantó 40/40.

        `ok` si llegó o ya pasó el punto. `stuck` si no se acercó nada: la
        cola aceptó la orden y no la ejecutó. `short` si se movió pero el
        plazo se acabó lejos del punto, junto al brazo.
        """
        if not self.wait_arrival:
            return "ok"
        link = self._link
        pose = getattr(link, "pose", None)
        if pose is None:
            return "ok"
        presupuesto = distance_mm / effective_speed_mm_s(
            distance_mm, self._mm_s(speed), self._acc()
        ) + self.arrival_extra_s
        limite = time.monotonic() + presupuesto
        mejor = float("inf")
        inicial: float | None = None
        quieto_desde: float | None = None
        previo: tuple[float, float] | None = None
        previo_en = 0.0
        while time.monotonic() < limite:
            if self._cancel:
                raise DrawCancelled()
            try:
                actual = await self._timed_pose(pose)
            except Exception:  # noqa: BLE001 - sin lectura seguimos dibujando
                return "ok"
            self._note_pose(actual)
            await self._publish_pose()
            px, py = float(actual[0]), float(actual[1])
            distancia = ((px - robot_x) ** 2 + (py - robot_y) ** 2) ** 0.5
            if inicial is None:
                inicial = distancia
            # Quieto en el último punto mandado: la cola entera ya se ejecutó.
            # Con CP=100 la esquina que se espera pudo quedar a 3 mm y nunca
            # "llegar"; sin esto se esperaban los 6 s con el brazo parado.
            fin = self._queue_end
            leido = time.monotonic()
            separadas = self._streamed_pose() is None or leido - previo_en >= _STILL_WINDOW_S
            if (
                separadas
                and previo is not None
                and fin is not None
                and math.hypot(px - previo[0], py - previo[1]) <= _STILL_MM
                and math.hypot(px - fin[0], py - fin[1]) <= _SETTLED_MM
            ):
                self._queue_idle = True
                return "ok"
            if separadas or previo is None:
                previo, previo_en = (px, py), leido
            if distancia <= self.arrival_tolerance_mm:
                return "ok"
            if ya_paso(mejor, distancia, self.arrival_tolerance_mm):
                return "ok"
            # Ya está junto al punto y no se acerca más: no es un fallo de
            # alcance. Seguir hasta el colchón de 6 s es la pausa entre trazos,
            # y tratarlo como "no llegó" marca un radio que se come el rótulo.
            ahora = time.monotonic()
            if distancia + 0.3 < mejor:
                quieto_desde = None
            elif distancia <= _SETTLED_MM:
                if quieto_desde is None:
                    quieto_desde = ahora
                elif ahora - quieto_desde >= _SETTLED_S:
                    return "ok"
            mejor = min(mejor, distancia)
            await asyncio.sleep(self.arrival_poll_s)
        if mejor <= _SETTLED_MM:
            return "ok"
        self._motion["timeouts"] = int(self._motion["timeouts"]) + 1
        lejos = mejor if mejor < float("inf") else -1.0
        logger.warning(
            "el brazo no llego a %.1f,%.1f en %.1f s; sigue a %.1f mm",
            robot_x,
            robot_y,
            presupuesto,
            lejos,
        )
        # Se movió menos de medio milímetro: la orden nunca llegó a ejecutarse.
        if inicial is not None and inicial - mejor < 0.5:
            return "stuck"
        if mejor > self.arrival_tolerance_mm:
            return "short"
        return "ok"

    def _radio(self, x: float, y: float) -> float:
        return (x * x + y * y) ** 0.5

    def _mas_adentro(self, x: float, y: float) -> bool:
        if self._radio_minimo is None:
            return False
        return self._radio(x, y) < self._radio_minimo

    def _marcar_borde(self, x: float, y: float) -> None:
        radio = self._radio(x, y)
        if self._radio_minimo is None or radio < self._radio_minimo:
            self._radio_minimo = radio

    async def _unstick(self) -> None:
        """Destraba la cola del controlador sin ir al robot.

        Medido tras una alarma: el MG400 acepta MovL con código 0 y el brazo no
        se mueve. Stop() devuelve -10000, ClearError() responde 0 pero no basta
        y ResetRobot() sí. Después de eso hay que soltar el socket y volver a
        conectar, porque el controlador cierra la conexión vieja.
        """
        self._resets_left -= 1
        logger.warning(
            "el brazo no se movio: reinicio la cola del controlador (quedan %d)",
            self._resets_left,
        )
        dashboard = getattr(self._link, "dashboard", None)
        if dashboard is not None:
            try:
                await asyncio.to_thread(dashboard, "ResetRobot()")
            except Exception:  # noqa: BLE001 - si no contesta, se reconecta igual
                logger.exception("ResetRobot() no respondio")
        await asyncio.sleep(self.unstick_sleep_s)
        self._drop()
        await self.connect()

    async def _en_limite(self) -> str:
        """Texto de alarma si el controlador está en error. Vacío si solo no se movió."""
        link = self._link
        mode_fn = getattr(link, "mode", None)
        if mode_fn is None:
            return ""
        try:
            mode = await asyncio.to_thread(mode_fn)
        except Exception:  # noqa: BLE001
            return ""
        if mode not in (9, 11):
            return ""
        detail = f"modo {mode}"
        errors_fn = getattr(link, "errors", None)
        if errors_fn is None:
            return detail
        try:
            raw = str(await asyncio.to_thread(errors_fn)).strip()
        except Exception:  # noqa: BLE001
            return detail
        return f"{detail} {raw}".strip()

    async def _soltar_limite(self) -> None:
        """Quita la alarma sin reiniciar el controlador ni repetir el punto ilegal."""
        dashboard = getattr(self._link, "dashboard", None)
        if dashboard is None:
            return
        for command in ("ClearError()", "EnableRobot()", "Continue()"):
            try:
                reply = await asyncio.to_thread(dashboard, command)
            except Exception:  # noqa: BLE001
                logger.exception("%s no respondio tras el limite", command)
                return
            code = int(getattr(reply, "code", -1))
            if code != 0:
                logger.warning("%s devolvio %s tras el limite", command, code)

    async def _pace(
        self,
        target: tuple[float, float, float],
        speed: int,
        distance_mm: float | None = None,
    ) -> None:
        """Deja pasar el tiempo justo para no llenar la cola del controlador.

        La cola llena es lo que provoca el -30000, y varios -30000 seguidos
        tumban el servicio TCP del robot. Se mantiene un colchón: se envía
        adelantado, pero nunca más de `pace_lead_s` segundos de movimiento.

        Confirmar la pose no sustituye este colchón. Con CP=100 el brazo
        recorta la esquina y la pose se aleja del punto antes de que el
        controlador consuma la orden; si eso cuenta como llegada, el envío
        se vuelve continuo y el socket se cae cerca de la orden 100.

        `distance_mm` es el largo de un arco; sin él se mide en línea recta.
        """
        if self.pace_lead_s <= 0:
            return
        now = self._clock()
        previous = self._pace_target
        if previous is None:
            self._pace_due = now
        else:
            distancia = (
                (target[0] - previous[0]) ** 2
                + (target[1] - previous[1]) ** 2
                + (target[2] - previous[2]) ** 2
            ) ** 0.5
            if distance_mm is not None:
                distancia = distance_mm
            self._pace_due = max(self._pace_due or now, now) + pace_gap_s(
                distancia, self._mm_s(speed), self._acc()
            )
            espera = self._pace_due - now - self.pace_lead_s
            if espera > 0:
                await self._sleep(espera)
        self._pace_target = target

    def _map(self, x: float, y: float, z: float) -> tuple[float, float, float, float]:
        """Punto del dibujo (mm) → X, Y, Z, R del robot.

        `z` llega como `z_draw` o `z_travel`: lápiz abajo o arriba. Con hoja
        enseñada, la altura real sale del plano de las esquinas en ese punto.
        """
        if self.frame is not None:
            scale, u0, v0 = self._fit
            robot_x, robot_y, plane_z, _rotation = self.frame.to_robot(u0 + scale * x, v0 + scale * y)
            plane_z -= self.paper_drop_mm
            real_z = plane_z if z == self.z_draw else plane_z + self.lift_mm
            robot_x, robot_y = _nonzero(robot_x), _nonzero(robot_y)
            return robot_x, robot_y, _nonzero(real_z), self.r_for(robot_x, robot_y)
        robot_x = _nonzero(self.origin_x + self.x_sign * (x - self._paper_w / 2))
        robot_y = _nonzero(self.origin_y + self.y_sign * (y - self._paper_h / 2))
        return robot_x, robot_y, _nonzero(float(z)), self.r_for(robot_x, robot_y)

    def _movl(self, x: float, y: float, z: float, _r: float, speed: int, cp: int) -> str:
        """MovL con el R que mantiene J4 fija; el R recibido no se usa."""
        r = self.r_for(x, y)
        return (
            f"MovL({x:.3f},{y:.3f},{z:.3f},{r:.3f},"
            f"SpeedL={int(speed)},AccL={int(self.acc_mm_s2)},CP={_blend(cp)})"
        )

    def _arc(
        self,
        via: tuple[float, float, float, float],
        end: tuple[float, float, float, float],
        speed: int,
        cp: int,
    ) -> str:
        """Arc con los mismos parámetros que el MovL de los trazos."""
        coords = ",".join(f"{value:.3f}" for value in (*via, *end))
        return (
            f"Arc({coords},SpeedL={int(speed)},AccL={int(self.acc_mm_s2)},CP={_blend(cp)})"
        )

    async def visit(
        self,
        x: float,
        y: float,
        z: float,
        r: float,
        speed: int | None = None,
        *,
        lift: float = 0.0,
    ) -> None:
        """Llega a (x, y, z), que es la altura del papel en ese punto.

        Con `lift`, el viaje va esa distancia por encima para no arrastrar el
        lápiz, y al llegar baja al plano. Sin eso la esquina calculada se
        quedaba a la altura de la marca, unos milímetros arriba de las otras.
        """
        await self.connect()
        rate = self.speed_travel if speed is None else int(speed)
        await self.prepare_motion(rate)
        self._pending = []
        await self.ensure_j4()
        clearance = max(0.0, float(lift))
        travel_z = z + clearance
        pose_fn = getattr(self._link, "pose", None)
        here: tuple[float, float, float, float] | None = None
        if pose_fn is not None:
            try:
                here = tuple(float(value) for value in await asyncio.to_thread(pose_fn))[:4]  # type: ignore[assignment]
            except Exception:  # noqa: BLE001 - sin pose se viaja directo
                here = None
        if here is not None and here[2] < travel_z - 0.5:
            await self._move(self._movl(here[0], here[1], travel_z, here[3], rate, 0))
            await self._wait_arrival(here[0], here[1], 0.0, rate)
            here = (here[0], here[1], travel_z, here[3])
        distance = 0.0 if here is None else math.hypot(x - here[0], y - here[1])
        at_travel = here is not None and abs(here[2] - travel_z) <= 0.5 and distance <= 0.5
        if not at_travel:
            await self._move(self._movl(_nonzero(x), _nonzero(y), _nonzero(travel_z), _nonzero(r), rate, 0))
            await self._wait_arrival(x, y, distance, rate)
        if clearance > 0.5:
            await self._move(self._movl(_nonzero(x), _nonzero(y), _nonzero(z), _nonzero(r), rate, 0))
            await self._wait_arrival(x, y, 0.0, rate)

    def _close_link(self) -> None:
        link = self._link
        self._link = None
        self._ready = False
        self._coords_set = False
        # Sin socket, lo preparado ya no vale: al reconectar se hace completo.
        self._prepared_rate = None
        # El feedback también muere con el socket; al reabrir se arranca otro.
        reader, self._feedback = self._feedback, None
        if reader is not None:
            reader.stop()
        close = getattr(link, "close", None)
        if close is None:
            return
        try:
            close()
        except OSError:
            return

    def _drop(self) -> None:
        """Suelta el socket. Si se reutiliza después de un fallo, el siguiente dibujo no obtiene respuesta."""
        self._close_link()

    # Órdenes del dashboard que cambian el estado del robot: después de una,
    # lo que se había preparado (cola reanudada, velocidad fijada) ya no vale.
    _RESETS_PREPARE = (
        "EnableRobot(",
        "DisableRobot(",
        "ResetRobot(",
        "EmergencyStop(",
        "Stop(",
        "Pause(",
    )

    async def ask(self, command: str, *, move: bool = False) -> tuple[int, str]:
        """Manda una orden y devuelve el código, sin cerrar el socket si el robot la rechaza.

        El dashboard (29999) sigue pasando por `_wire`: no admite dos preguntas
        a la vez. El puerto de movimiento (30003) es otro socket y usa
        `_move_wire`, así un jog ya no espera a que termine el sondeo de estado.
        `ensure` abre el enlace sin reconfigurar el robot; eso queda para cuando
        hay que moverlo.
        """
        await self.ensure()
        link = self._link
        method = link.move if move else link.dashboard  # type: ignore[attr-defined]
        try:
            async with self._move_wire if move else self._wire:
                reply = await asyncio.to_thread(method, command)
        except OSError as exc:
            logger.warning("consola: %s se cortó (%s)", command, exc)
            async with self._io:
                if self._link is link:
                    self._close_link()
            raise
        except Exception:
            logger.exception("consola: %s no se pudo enviar", command)
            async with self._io:
                if self._link is link:
                    self._close_link()
            raise
        code = int(getattr(reply, "code", -99999))
        logger.info("consola %s -> %s", command, code)
        if not move and code == 0 and command.startswith(self._RESETS_PREPARE):
            # Habilitar, deshabilitar, parar, pausar… cambian el estado: el
            # próximo jog o paso vuelve a preparar completo.
            self._prepared_rate = None
        return code, str(getattr(reply, "value", ""))

    async def prepare_motion(self, percent: int | None = None) -> None:
        """Reanuda la cola antes de un jog o un paso. Sin esto el brazo acepta la orden y no se mueve.

        El porcentaje, si llega, es el del joystick. Si no, se queda el del dibujo.
        No se guarda en el cliente: el siguiente retrato vuelve a su propia velocidad.

        Si el enlace ya quedó preparado con esta misma velocidad, no se repite:
        eran 4 viajes TCP (RobotMode + ClearError + Continue + SpeedFactor) en
        cada jog y en cada paso, y es lo que hacía sentir lento el panel.
        """
        await self.connect()
        rate = self.speed_factor if percent is None else int(percent)
        if self._prepared_rate == rate:
            return
        await asyncio.to_thread(self._link.prepare, rate)  # type: ignore[attr-defined]
        self._prepared_rate = rate

    async def _move(self, command: str, retry: list[str] | None = None) -> None:
        from app.robot.mg400 import MG400Error, QUEUE_FULL_CODE

        self.commands.append(command)
        self._sent += 1
        started = time.monotonic()
        retries = 0
        while True:
            try:
                reply = await asyncio.to_thread(self._link.move, command)  # type: ignore[attr-defined]
            except Exception:
                logger.exception("orden %d: %s no se pudo enviar", self._sent, command)
                await self._diagnose()
                self._drop()
                raise
            # Cola llena: el brazo está dibujando y no admite más órdenes por
            # ahora. Se reenvía; cortar aquí dejaba el dibujo a medias con el
            # robot todavía moviéndose.
            if getattr(reply, "code", None) != QUEUE_FULL_CODE:
                break
            retries += 1
            if retries > self.queue_retries:
                logger.error("orden %d: la cola no se liberó en %d reintentos", self._sent, retries)
                await self._diagnose()
                self._drop()
                raise MG400Error(f"{command} rechazada: cola llena tras {retries} reintentos")
            if retries == 1 or retries % 50 == 0:
                logger.warning(
                    "orden %d/%d: cola llena, esperando (reintento %d)",
                    self._sent,
                    self._total,
                    retries,
                )
            # Espera creciente: reenviar cada 50 ms mantenía la cola clavada en
            # el límite y el controlador terminaba cerrando el puerto TCP.
            await asyncio.sleep(min(self.queue_retry_s * retries, 1.0))
        elapsed = time.monotonic() - started
        code = getattr(reply, "code", "?")
        if getattr(reply, "ok", False):
            if elapsed >= SLOW_REPLY_S:
                logger.warning(
                    "orden %d/%d: el robot tardo %.1f s en aceptar %s (cola llena)",
                    self._sent,
                    self._total,
                    elapsed,
                    command,
                )
            elif self._sent % LOG_EVERY == 0:
                logger.info("orden %d/%d enviada: %s", self._sent, self._total, command)
            else:
                logger.debug("orden %d -> %s (%.3f s): %s", self._sent, code, elapsed, command)
            return
        logger.error(
            "orden %d/%d: %s devolvio %s tras %.1f s, respuesta cruda %r",
            self._sent,
            self._total,
            command,
            code,
            elapsed,
            getattr(self._link, "last_raw", b""),
        )
        # Conexión caída (respuesta vacía). Medido: el controlador queda sano,
        # así que se reconecta y se reenvía la misma orden en vez de abortar el
        # dibujo a medias (pasó al 56.8 % tras 515 órdenes).
        while code == -99999 and self._reconnects_left > 0:
            self._reconnects_left -= 1
            logger.warning(
                "orden %d/%d: conexion cortada, reconectando (quedan %d)",
                self._sent,
                self._total,
                self._reconnects_left,
            )
            self._drop()
            try:
                await self.connect()
                for again in retry or [command]:
                    reply = await asyncio.to_thread(self._link.move, again)  # type: ignore[attr-defined]
                    if not getattr(reply, "ok", False):
                        break
            except Exception:  # noqa: BLE001 - se reintenta el reenvío
                logger.exception("orden %d: no se pudo reconectar", self._sent)
                continue
            code = getattr(reply, "code", "?")
            if getattr(reply, "ok", False):
                return
        await self._diagnose()
        alarm = await self._alarm()
        self._drop()
        detail = " sin respuesta del controlador" if code == -99999 else ""
        if alarm:
            detail += f" alarma {alarm}"
        raise MG400Error(f"{command} devolvio {code}{detail}")

    async def _diagnose(self) -> None:
        """Lee el estado del controlador por el dashboard antes de soltar el socket."""
        dashboard = getattr(self._link, "dashboard", None)
        if dashboard is None:
            return
        for command in ("RobotMode()", "GetErrorID()", "GetPose()"):
            try:
                async with self._wire:
                    reply = await asyncio.to_thread(dashboard, command)
            except Exception as exc:  # noqa: BLE001
                logger.error("diagnostico %s: sin respuesta (%s)", command, exc)
                continue
            logger.error(
                "diagnostico %s -> %s {%s} crudo %r",
                command,
                getattr(reply, "code", "?"),
                getattr(reply, "value", ""),
                getattr(self._link, "last_raw", b""),
            )

    async def _alarm(self) -> str:
        errors = getattr(self._link, "errors", None)
        if errors is None:
            return ""
        try:
            return str(await asyncio.to_thread(errors)).strip()
        except Exception:
            return ""

    async def _dashboard(self, command: str, *, required: bool = True) -> bool:
        from app.robot.mg400 import MG400Error

        self.commands.append(command)
        try:
            async with self._wire:
                reply = await asyncio.to_thread(self._link.dashboard, command)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s no se pudo enviar (%s)", command, exc)
            if required:
                self._drop()
                raise
            return False
        logger.info("%s -> %s", command, getattr(reply, "code", "?"))
        if not getattr(reply, "ok", False):
            if required:
                self._drop()
                raise MG400Error(f"{command} devolvio {getattr(reply, 'code', '?')}")
            return False
        return True

    async def _sync(self) -> None:
        self.commands.append("Sync()")
        logger.info("%d ordenes enviadas; Sync() espera a que el brazo termine", self._sent)
        started = time.monotonic()
        try:
            await asyncio.to_thread(self._link.sync)  # type: ignore[attr-defined]
        except Exception:
            logger.exception("Sync() fallo tras %.1f s", time.monotonic() - started)
            await self._diagnose()
            self._drop()
            raise
        logger.info("Sync() termino en %.1f s", time.monotonic() - started)

    @staticmethod
    def _validate(trajectory: Trajectory) -> None:
        from app.robot.mg400 import MG400Error

        if trajectory.width_mm <= 0 or trajectory.height_mm <= 0:
            raise MG400Error("la trayectoria no trae el tamano del papel")
        # Un arco puede asomarse al borde lo que mide la tolerancia más gruesa
        # del planificador (0.35 mm). Eso no saca el lápiz de la hoja.
        tolerance = 0.4
        for segment in trajectory.segments:
            for point in segment.points:
                x, y = point[0], point[1]
                outside = (
                    x < -tolerance
                    or y < -tolerance
                    or x > trajectory.width_mm + tolerance
                    or y > trajectory.height_mm + tolerance
                )
                if outside:
                    raise MG400Error(f"punto fuera del papel: {x:.2f}, {y:.2f}")


def _nonzero(value: float) -> float:
    """El MG400 marca error si una orden le pide llegar exactamente a 0."""
    if abs(value) >= 0.001:
        return value
    return 0.001 if value >= 0 else -0.001


def _wrap(degrees: float) -> float:
    """Diferencia de ángulos llevada a ±180."""
    return (degrees + 180.0) % 360.0 - 180.0


def _blend(value: int) -> int:
    """CP del MG400 va de 1 a 100. 0 es parámetro fuera de rango y corta la cola."""
    return min(100, max(1, int(value)))


def _near(left: list[float], right: list[float], tolerance: float = 0.05) -> bool:
    return ((left[0] - right[0]) ** 2 + (left[1] - right[1]) ** 2) ** 0.5 <= tolerance


def _distance(left: list[float] | None, right: list[float]) -> float:
    """Distancia en el plano entre dos puntos del dibujo (mm)."""
    if left is None:
        return float("inf")
    return ((left[0] - right[0]) ** 2 + (left[1] - right[1]) ** 2) ** 0.5


# CP=100 no pisa el vértice: la punta pasa a unos milímetros por dentro.
# 0.5 mm dejaba el porcentaje clavado y el cierre esperando un punto imposible.
_BLEND_REACH_MM = 12.0


def fraction_along(
    points: list[tuple[float, float, float]],
    pose: tuple[float, float],
    cursor: int,
    tolerance_mm: float,
) -> tuple[float, int]:
    """Fracción de la trayectoria que la pose ya dejó atrás.

    `points` es (x del robot, y del robot, milímetros recorridos en la hoja).
    El cursor solo avanza, hasta el punto más cercano que siga cerca de la
    punta. Recortar una esquina cuenta: si no, el porcentaje se congela.
    """
    if not points:
        return 0.0, 0
    total = points[-1][2] or 1.0
    last = len(points) - 1
    if cursor > last:
        return 1.0, cursor
    cursor = min(max(0, cursor), last)
    reach = max(float(tolerance_mm), _BLEND_REACH_MM)
    px, py = pose
    best = cursor
    best_d = math.hypot(px - points[cursor][0], py - points[cursor][1])
    worsen = 0
    for index in range(cursor + 1, last + 1):
        dist = math.hypot(px - points[index][0], py - points[index][1])
        if dist <= best_d:
            best_d = dist
            best = index
            worsen = 0
            continue
        worsen += 1
        if worsen >= 6 and best_d <= reach:
            break
    if best_d > reach:
        if cursor <= 0:
            return 0.0, cursor
        return min(0.999, points[cursor - 1][2] / total), cursor
    if best >= last:
        return 1.0, last + 1
    return min(0.999, points[best][2] / total), best


def ya_paso(mejor_mm: float, actual_mm: float, tolerancia_mm: float) -> bool:
    """¿El brazo ya dejó atrás el punto?

    Con varias órdenes en vuelo, el punto que se espera puede haber quedado
    atrás antes de la primera lectura. Si la distancia vuelve a crecer después
    de haberse acercado, seguir esperando la llegada exacta es tiempo perdido.
    """
    if mejor_mm == float("inf"):
        return False
    return actual_mm > mejor_mm + 2.0 * tolerancia_mm


def _axis_sign(value: int, name: str) -> int:
    from app.robot.mg400 import MG400Error

    if value not in (-1, 1):
        raise MG400Error(f"{name} tiene que ser 1 o -1")
    return value


def _dotenv() -> dict[str, str]:
    """Lee `windows/backend/.env` con el mismo formato que el proveedor del boceto."""
    path = Path(__file__).resolve().parents[2] / ".env"
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _setting(name: str, default: str = "") -> str:
    """La variable de entorno gana; si no está, se usa el .env."""
    raw = os.environ.get(name)
    if raw is not None and raw.strip():
        return raw.strip()
    return _dotenv().get(name, default).strip()


def arcs_enabled() -> bool:
    """`ROBOT_ARCS=0` vuelve a mandar las curvas como rectas cortas."""
    return _setting("ROBOT_ARCS", "1").lower() not in {"0", "false", "no"}


def configure_logging() -> None:
    """Saca el logger `robot` a la consola de uvicorn, que solo configura los suyos."""
    level = _setting("ROBOT_LOG_LEVEL", "INFO").upper()
    logger.setLevel(getattr(logging, level, logging.INFO))
    if logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s ROBOT %(levelname)s %(message)s", "%H:%M:%S"))
    logger.addHandler(handler)


def robot_from_env() -> RobotClient:
    """`ROBOT_BACKEND=mock` (default) o `mg400`."""
    configure_logging()
    backend = _setting("ROBOT_BACKEND", "mock").lower() or "mock"
    if backend == "mock":
        return MockRobotClient()
    if backend == "mg400":
        return MG400Client.from_env()
    from app.robot.mg400 import MG400Error

    raise MG400Error(f"ROBOT_BACKEND desconocido: {backend}")

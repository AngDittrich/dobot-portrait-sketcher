"""Recorre un retrato de ejemplo en el aire y compara rectas contra arcos.

No necesita key de IA ni hoja calibrada. El dibujo se hace a la altura en que
esté el brazo al arrancar: nunca baja de ahí, solo sube 3 mm en cada salto.

    python tools/prueba_aire.py --host 192.168.1.6
    python tools/prueba_aire.py --host 192.168.1.6 --velocidad 100 --rectas
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import threading
import time
from pathlib import Path

import cv2

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.pipeline import vectorize as vectorize_ops  # noqa: E402
from app.pipeline.arcs import arc_length  # noqa: E402
from app.pipeline.caption import append_caption  # noqa: E402
from app.pipeline.robot_path import plan_robot_path  # noqa: E402
from app.robot.client import (  # noqa: E402
    DrawCancelled,
    MG400Client,
    Segment,
    Trajectory,
    configure_logging,
)
from app.robot.mg400 import MG400Link  # noqa: E402

STYLES = BACKEND.parent / "frontend" / "public" / "styles"
RESULTS = BACKEND / "data" / "pruebas_aire"
LIFT_MM = 3.0
SPEED_PERCENT = 50
# Radio que el MG400 alcanza con holgura.
REACH_MM = (205.0, 425.0)


def planear(style: str, width_mm: float, use_arcs: bool) -> tuple[Trajectory, dict]:
    image = cv2.imread(str(STYLES / f"{style}.jpg"))
    if image is None:
        raise SystemExit(f"No encuentro el retrato {style}.jpg en {STYLES}")
    mask, _ = vectorize_ops.trim_to_ink(vectorize_ops.mask_from_dark(image))
    height, width = mask.shape[:2]
    strokes = vectorize_ops.strokes_from_centerline(
        mask, min_length_px=10, bridge_gap_px=16, bridge_angle_deg=60
    )
    strokes = [stroke for stroke, _ in vectorize_ops.order_strokes(strokes)]
    caption_from = len(strokes)
    strokes, height = append_caption(strokes, width, height)
    planned = plan_robot_path(
        strokes,
        mask,
        width,
        height,
        caption_from=caption_from,
        target_width_mm=width_mm,
        max_seconds=150.0,
        use_arcs=use_arcs,
    )
    stats = planned["stats"]
    segments = [Segment(**segment) for segment in planned["segments"]]
    return Trajectory(segments, stats["target_width_mm"], stats["height_mm"]), stats


def estimar(trajectory: Trajectory, percent: int) -> float:
    """Segundos previstos a esa velocidad global."""
    speed, acc = SPEED_PERCENT * percent / 100, 100.0 * percent / 100
    total = 0.0
    for segment in trajectory.segments:
        at = segment.points[0]
        if segment.type == "travel":
            total += 2 * vectorize_ops._move_seconds(LIFT_MM, 2 * speed, acc)
            total += vectorize_ops._move_seconds(segment.length, 2 * speed, acc)
            continue
        for move in segment.moves or [{"to": point} for point in segment.points[1:]]:
            via = move.get("via")
            length = arc_length(at, via, move["to"]) if via else math.dist(at, move["to"])
            total += vectorize_ops._move_seconds(length, speed, acc)
            at = move["to"]
    return total


def revisar_alcance(trajectory: Trajectory, center: tuple[float, float]) -> None:
    half_w, half_h = trajectory.width_mm / 2, trajectory.height_mm / 2
    corners = [math.hypot(center[0] + a * half_w, center[1] + b * half_h) for a in (-1, 1) for b in (-1, 1)]
    if center[0] - half_w < REACH_MM[0] or max(corners) > REACH_MM[1]:
        raise SystemExit("Ese tamaño no cabe en el alcance del brazo. Usa --ancho más chico.")


async def dibujar(args: argparse.Namespace) -> dict:
    trajectory, stats = planear(args.retrato, args.ancho, not args.rectas)
    center = (args.x, args.y)
    revisar_alcance(trajectory, center)

    link = await asyncio.to_thread(MG400Link, args.host)
    try:
        x, y, z, _r = await asyncio.to_thread(link.pose)
    finally:
        link.close()
    if not REACH_MM[0] <= math.hypot(x, y) <= REACH_MM[1]:
        raise SystemExit("El brazo está muy recogido o muy estirado. Llévalo al centro y repite.")

    expected = estimar(trajectory, args.velocidad)
    kind = "rectas" if args.rectas else "arcos"
    print(f"\nRetrato '{args.retrato}' con {kind}: {stats['orders']} órdenes de dibujo.")
    print(f"Tamaño {trajectory.width_mm:.0f} x {trajectory.height_mm:.0f} mm, centro X{center[0]:.0f} Y{center[1]:.0f}.")
    print(f"Altura: Z {z:.1f} (la actual) y {LIFT_MM:.0f} mm más arriba en los saltos.")
    print(f"Velocidad global {args.velocidad} %. Tiempo previsto: {expected:.0f} s.")
    if not args.si:
        print("\nLa muñeca puede girar al empezar. Ten la mano en el paro de emergencia.")
        if input("Escribe SI para mover el brazo: ").strip().lower() not in {"si", "sí"}:
            raise SystemExit("No se movió nada.")

    client = MG400Client(
        host=args.host,
        z_draw=z,
        z_travel=z + LIFT_MM,
        origin_x=center[0],
        origin_y=center[1],
        x_sign=1,
        y_sign=1,
        speed_factor=SPEED_PERCENT,
        global_speed=args.velocidad,
        feedback_pose=not args.preguntar_pose,
    )
    shown = -1

    async def progreso(value: float, _segment: Segment) -> None:
        nonlocal shown
        if int(value * 10) > shown:
            shown = int(value * 10)
            print(f"  {shown * 10} %")

    started = time.monotonic()
    job = asyncio.create_task(client.draw(trajectory, progreso))
    if not args.si:
        print("ENTER detiene el brazo.")
        loop = asyncio.get_running_loop()

        def esperar_enter() -> None:
            input()
            if not job.done():
                loop.call_soon_threadsafe(lambda: loop.create_task(client.cancel()))

        threading.Thread(target=esperar_enter, daemon=True).start()
    result = "completo"
    try:
        await job
    except DrawCancelled:
        result = "detenido"
        await client.finish_cancel()
    except asyncio.CancelledError:
        # Ctrl+C: se corta igual que con ENTER antes de salir.
        result = "detenido"
        await client.cancel()
        await client.finish_cancel()
    except Exception as exc:  # noqa: BLE001 - la falla también se guarda
        result = f"falla: {exc}"
        await client.cancel()
        await client.finish_cancel()
    seconds = time.monotonic() - started
    motion = client.motion_stats
    return {
        "resultado": result,
        "tipo": kind,
        "retrato": args.retrato,
        "velocidad": args.velocidad,
        "ordenes": stats["orders"],
        "poses_preguntadas": motion["pose_reads"],
        "poses_del_30004": motion["pose_streamed"],
        "segundos": round(seconds, 1),
        "previsto": round(expected, 1),
        "pausas_largas": motion["long_waits"],
        "segundos_en_pausas": round(float(motion["long_wait_s"]), 1),
        "movimientos_sin_llegar": motion["timeouts"],
        "puntos_saltados": motion["skipped_orders"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="192.168.1.6")
    parser.add_argument("--retrato", default="retrato", help="retrato, caricatura, anime o cartoon")
    parser.add_argument("--rectas", action="store_true", help="como antes, sin arcos")
    parser.add_argument("--preguntar-pose", action="store_true", help="GetPose en cada orden, como antes")
    parser.add_argument("--velocidad", type=int, default=20, help="porcentaje global, de 1 a 100")
    parser.add_argument("--ancho", type=float, default=100.0, help="ancho del dibujo en mm")
    parser.add_argument("--x", type=float, default=310.0)
    parser.add_argument("--y", type=float, default=0.0)
    parser.add_argument("--si", action="store_true", help="no pregunta (solo para el simulador)")
    args = parser.parse_args()
    args.velocidad = min(100, max(1, args.velocidad))
    configure_logging()
    try:
        data = asyncio.run(dibujar(args))
    except OSError as exc:
        raise SystemExit(f"No pude conectar con {args.host}: {exc}") from exc
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_{data['tipo']}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nResultado")
    for name, value in data.items():
        print(f"  {name.replace('_', ' ')}: {value}")
    print(f"\nGuardado en {path}")


if __name__ == "__main__":
    main()

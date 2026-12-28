"""API de la Cabina de Retratos (Dobot MG400).

Contrato que consume el frontend React (`windows/frontend`):

    POST /api/sketch        foto (data URL) -> boceto + SVG + trayectoria
    POST /api/jobs          boceto aprobado  -> trabajo de dibujo del robot
    GET  /api/jobs/{id}     progreso del trabajo
    GET  /api/health        estado del backend y de los modelos
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import sys
import threading
import time
import uuid
from pathlib import Path

import cv2
import numpy as np

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import Body, FastAPI, Header, HTTPException, Query, Request, Response  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

from app.imaging import decode_data_url, encode_data_url, fit_max_side  # noqa: E402
from app import archive as archive_ops  # noqa: E402
from app import photoboot  # noqa: E402
from app.pipeline import framing, providers  # noqa: E402
from app.pipeline import vectorize as vectorize_ops  # noqa: E402
from app.pipeline.caption import append_caption  # noqa: E402
from app.pipeline.robot_path import plan_robot_path  # noqa: E402
from app.pipeline.providers import DEFAULT_STYLE, resolve_style  # noqa: E402
from app.pipeline.portrait import PortraitRenderer  # noqa: E402
from app.admin_ops import (  # noqa: E402
    AdminOpError,
    describe_alarms,
    issue_token,
    mode_label,
    pin_ok,
    plan,
    rate_for,
    token_ok,
)
from app import remote  # noqa: E402
from app.robot import busy  # noqa: E402
from app.robot.booth import (  # noqa: E402
    BoothError,
    apply_booth,
    booth_from_client,
    client_from_booth,
    load_booth,
    parse_booth,
    simulated_only,
    write_booth,
)
from app.robot.client import (  # noqa: E402
    HOLD_AXES,
    DrawCancelled,
    MockRobotClient,
    Segment,
    Trajectory,
    arcs_enabled,
    configure_logging,
    robot_from_env,
)
from app.web import serve_frontend  # noqa: E402
from app.store import Job, JobStore, Sketch, SketchStore  # noqa: E402
from app.robot import frame as frame_ops  # noqa: E402
from app.robot import sheet as sheet_ops  # noqa: E402
from app.robot import stack as stack_ops  # noqa: E402
from app.robot.frame import Frame, FrameError  # noqa: E402
from app.robot.stack import StackError  # noqa: E402
from app.robot.text import syscom_trajectory  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = Path(os.environ.get("MODELS_DIR", ROOT / "models"))
# Con SAVE_RAW=1 cada captura cruda queda en disco (windows/backend/captures).
# Sirve para volver a correr el boceto sobre la misma foto al ajustar params.
SAVE_RAW = os.environ.get("SAVE_RAW", "").lower() in {"1", "true", "yes"}
CAPTURES_DIR = ROOT / "captures"


def save_raw_capture(image) -> None:
    """Guarda la foto tal como llegó del navegador (solo con SAVE_RAW=1)."""
    if not SAVE_RAW:
        return
    CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    cv2.imwrite(str(CAPTURES_DIR / f"capture_{stamp}.jpg"), image)

app = FastAPI(title="Dobot Portrait Sketcher API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        # La app de Android (android/capacitor) sirve la UI desde
        # https://localhost, así que su origen no es un puerto de Vite: sin
        # esta línea el APK se queda con la pantalla en «convirtiendo» porque
        # el navegador rechaza la primera llamada.
        "https://localhost",
        "capacitor://localhost",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

remote.install(app)

FACE_MODEL = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
renderer = PortraitRenderer(MODELS_DIR)
# Los modelos de OpenCV no aguantan dos fotos a la vez: la comparación del panel
# pide dos bocetos juntos y uno fallaba con error 500.
_renderer_lock = threading.Lock()
configure_logging()
robot = robot_from_env()
try:
    _saved_booth = load_booth()
except BoothError:
    logging.getLogger("robot").exception("robot.json ignorado; sigo con .env")
    _saved_booth = None
# ROBOT_SIMULADO=1 gana a la calibración guardada: con él nunca se abre un
# socket al brazo, aunque robot.json apunte al real.
if simulated_only():
    robot = MockRobotClient()
elif _saved_booth:
    try:
        robot = client_from_booth(_saved_booth)
    except Exception:  # noqa: BLE001 - una calibración rota no tumba la cabina
        logging.getLogger("robot").exception("robot.json ignorado; sigo con .env")
robot_log = logging.getLogger("robot")
sketches = SketchStore()
jobs = JobStore()
# Contadores desde el arranque (el JobStore es LRU y olvida; esto no).
activity_totals = {"done": 0, "error": 0}
# Por qué el último retrato salió sin IA. Vacío si entró: el panel avisa con esto.
ai_health = {"problem": ""}


def remaining_eta_seconds(estimated_seconds: float, started_at: float, now: float | None = None) -> float:
    """ETA basada en el reloj real, incluidos los costes no geométricos."""
    elapsed = time.monotonic() if now is None else float(now)
    return max(0.0, float(estimated_seconds) - (elapsed - float(started_at)))


def _simulated() -> bool:
    return robot.name != "mg400" or bool(getattr(robot, "dry_run", False))


def _paper_stack() -> stack_ops.Stack | None:
    try:
        return stack_ops.load(_simulated())
    except StackError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _follow_stack(frame: Frame | None = None, *, drawing: bool = False) -> float:
    """Pone el plano del robot a la altura de la pila y devuelve cuánto bajó.

    `frame` son esquinas que llegan del panel: si todavía no se guardan, se
    acaban de tomar y ya están a la altura de hoy.
    """
    stack = _paper_stack()
    if drawing and stack is not None and stack.left < 1:
        raise HTTPException(status_code=409, detail="no quedan hojas: pon papel y regístralo en el panel")
    drop = 0.0 if stack is None else stack.drop_mm
    if frame is not None and not stack_ops.same_corners(frame, getattr(robot, "frame", None)):
        drop = 0.0
    setter = getattr(robot, "set_paper_drop", None)
    if callable(setter):
        setter(drop)
    return drop


def _count_sheet(job: Job) -> None:
    """Descuenta la hoja en cuanto tuvo tinta, aunque el dibujo se haya cortado."""
    if job.progress <= 0:
        return
    try:
        stack = stack_ops.load(_simulated())
        if stack is None:
            return
        stack = stack_ops.use_sheet(stack)
        stack_ops.save(stack, _simulated())
        robot_log.info("%s: quedan %d hojas, el papel bajó %.2f mm", job.id, stack.left, stack.drop_mm)
    except (StackError, OSError):
        robot_log.exception("%s: no se pudo descontar la hoja", job.id)


async def _mark_cancelled(job: Job) -> None:
    """El dibujo se cortó a propósito: no cuenta como fallo del robot."""
    job.status = "error"
    job.error = "cancelado"
    finish = getattr(robot, "finish_cancel", None)
    if finish is not None:
        await finish()
    robot_log.info("%s: cancelado", job.id)


class SketchParams(BaseModel):
    """Ajustes del boceto (los mismos que se tocan en el laboratorio)."""

    sigma: float = Field(1.2, ge=0.2, le=4.0)
    phi: float = Field(40.0, ge=1.0, le=80.0)
    epsilon: float = Field(0.0, ge=0.0, le=0.5)
    contrast: float = Field(0.7, ge=0.0, le=1.0)
    threshold: float = Field(0.12, ge=0.02, le=0.9)
    bg_threshold: float = Field(0.28, ge=0.02, le=0.9)
    beard_thresh: float = Field(0.45, ge=0.02, le=0.9)
    use_landmarks: bool = True
    target_width_mm: float = Field(140.0, ge=20.0, le=400.0)
    rotate: bool = Field(False, description="Gira el retrato 90 grados. Apagado: arriba es la esquina enseñada")
    simplify_px: float = Field(2.5, ge=0.0, le=5.0)
    smooth_iters: int = Field(2, ge=0, le=4, description="Pasadas Chaikin antes de RDP (lineas mas rectas)")
    min_stroke_px: float = Field(12.0, ge=1.0, le=80.0)
    # Union de trazos: solo si el hueco es pequeño y la linea sigue recta.
    bridge_gap_px: float = Field(16.0, ge=0.0, le=40.0)
    bridge_angle_deg: float = Field(40.0, ge=0.0, le=180.0)
    # Umbrales del modelo de line art (1 = papel, 0 = linea).
    lineart_strong: float = Field(0.72, ge=0.0, le=1.0)
    lineart_weak: float = Field(0.86, ge=0.0, le=1.0)
    # Ruta opcional de line art estilo anime (opt-in, por defecto XDoG).
    use_lineart: bool = False
    # Tope de tiempo de dibujo: si el retrato sale largo se recorta el
    # detalle fino para que el robot no se eternice en la expo.
    # 150 s deja margen bajo el límite de 180 s del MG400 sin podar
    # retratos normales (50-70 s sin podar).
    max_draw_seconds: float = Field(150.0, ge=5.0, le=600.0)
    # Ruta nueva: el boceto lo dibuja un modelo de imagen (ver providers.py).
    # use_ai=False obliga al XDoG de siempre, que queda como respaldo sin red.
    use_ai: bool = True
    ai_min_stroke_px: float = Field(
        10.0, ge=1.0, le=40.0, description="Trazos mínimos que sobreviven al trazar la tinta"
    )
    # Unión de los huecos de la binarización antes de adelgazar. Sin esto la
    # línea se corta donde el modelo aclaró la pluma y el dibujo sale a guiones.
    ai_bridge_gap_px: float = Field(16.0, ge=0.0, le=40.0)
    ai_bridge_angle_deg: float = Field(60.0, ge=0.0, le=180.0)


class SketchRequest(BaseModel):
    image: str = Field(..., description="Foto capturada en base64 (data URL)")
    params: SketchParams = Field(default_factory=SketchParams)
    # Ids de rasgo (chef, sombrero…). El texto libre no se reenvía al modelo.
    traits: list[str] = Field(default_factory=list)
    # Cuál de los dos va primero: retrato o anime. Otro valor cae en retrato.
    style: str = DEFAULT_STYLE
    # photo: la misma ruta que un visitante. ink: calca lo oscuro, sin modelo
    # y, salvo que se pida con `caption`, sin el rótulo SYSCOM ROBOTICS.
    source: str = Field("photo", pattern="^(photo|ink)$")
    caption: bool = False
    # Si esa misma foto ya tiene dibujo de la IA en el archivo, se usa ese.
    reuse: bool = False
    # Solo con ink: ancho entre alto de la foto de origen. Acerca el dibujo a
    # cabeza y hombros y lo deja en ese mismo marco.
    frame_ratio: float | None = Field(None, ge=0.3, le=3.0)


class JobRequest(BaseModel):
    sketch_id: str | None = None
    image: str | None = Field(default=None, description="Alternativa a sketch_id")


def build_sketch(
    image,
    params: SketchParams,
    drawing: providers.Drawing | None = None,
    source: str = "photo",
    caption: bool = False,
    frame_ratio: float | None = None,
    fallback_reason: str | None = None,
) -> dict:
    """Foto -> líneas -> trazos -> SVG + trayectoria en mm.

    `drawing` son las líneas que puso el proveedor de IA (`providers.py`). Sin
    él, una foto va al XDoG congelado.

    `source="ink"` no llama al modelo: lo oscuro de la imagen ya es la tinta,
    y solo lleva el rótulo si se pide con `caption`. Una foto lo lleva siempre.
    """
    if source not in {"photo", "ink"}:
        raise ValueError("source tiene que ser photo o ink")
    ai_meta: dict | None = None
    mask = None
    stages: dict = {}
    with_caption = True
    framed = False
    if source == "ink":
        lines = image
        if frame_ratio:
            zoomed = framing.zoom_portrait(image, FACE_MODEL, frame_ratio)
            if zoomed is not None:
                lines, framed = zoomed, True
        mask = vectorize_ops.mask_from_dark(lines)
        if int(mask.max()) == 0:
            raise ValueError("la imagen no tiene líneas oscuras")
        ai_meta = {"provider": "tinta", "model": "calco", "seconds": 0}
        with_caption = caption
    elif drawing is not None:
        mask, ai_meta, stages = drawing.mask, drawing.meta, drawing.stages
    elif fallback_reason is not None:
        ai_meta = {"provider": "xdog", "fallback_reason": fallback_reason}

    portrait: dict = {}
    face_box = None
    if mask is not None:
        # Con el encuadre ya hecho, recortar el papel cambiaría el marco.
        mask, origin = (mask, (0, 0)) if framed else vectorize_ops.trim_to_ink(mask)
        raw_box = (ai_meta or {}).get("face_box")
        if raw_box:
            face_box = (
                float(raw_box[0]) - origin[0],
                float(raw_box[1]) - origin[1],
                float(raw_box[2]),
                float(raw_box[3]),
            )
        crop_height, crop_width = mask.shape[:2]
        # Línea central: cada trazo que dibuja el modelo se recorre una sola vez.
        # Trazarlo por contorno recorría los dos bordes y en papel se veía doble,
        # sobre todo donde el modelo aprieta la pluma (pelo, cuello, audífonos).
        strokes_px = vectorize_ops.strokes_from_centerline(
            mask,
            min_length_px=params.ai_min_stroke_px,
            bridge_gap_px=params.ai_bridge_gap_px,
            bridge_angle_deg=params.ai_bridge_angle_deg,
        )
        if source == "ink" and not strokes_px:
            raise ValueError("no salió ningún trazo de esa imagen")
        portrait_ms = int(float((ai_meta or {}).get("seconds") or 0) * 1000)
        face_detected = source != "ink"
    else:
        with _renderer_lock:
            portrait = renderer.render(
                image,
                sigma=params.sigma,
                phi=params.phi,
                epsilon=params.epsilon,
                contrast=params.contrast,
                threshold=params.threshold,
                bg_threshold=params.bg_threshold,
                beard_thresh=params.beard_thresh,
                use_landmarks=params.use_landmarks,
                use_lineart=params.use_lineart,
                lineart_strong=params.lineart_strong,
                lineart_weak=params.lineart_weak,
            )
        mask = portrait["mask"]
        crop = portrait["crop"]
        crop_height, crop_width = crop.shape[:2]
        strokes_px = vectorize_ops.strokes_from_mask(mask, min_length_px=params.min_stroke_px)
        portrait_ms = portrait["total_ms"]
        face_detected = portrait["face"] is not None

    ordered = [stroke for stroke, _ in vectorize_ops.order_strokes(strokes_px)]
    caption_from = len(ordered)
    # Altura donde acaba el retrato y empieza el rótulo.
    caption_top = float(crop_height)
    if with_caption:
        ordered, crop_height = append_caption(ordered, crop_width, crop_height)
        ends = [float(stroke[:, 1].max()) for stroke in ordered[:caption_from]]
        starts = [float(stroke[:, 1].min()) for stroke in ordered[caption_from:]]
        if ends and starts:
            caption_top = (max(ends) + min(starts)) / 2.0
    strokes_before = len(ordered)
    before = vectorize_ops.render_black_strokes(ordered, crop_width, crop_height, thickness=2)
    planned = plan_robot_path(
        ordered,
        mask,
        crop_width,
        crop_height,
        caption_from=caption_from,
        target_width_mm=params.target_width_mm,
        max_seconds=params.max_draw_seconds,
        face_box=face_box,
        rotate=params.rotate,
        use_arcs=arcs_enabled(),
    )
    ordered = planned["strokes"]
    trajectory_stats = planned["stats"]
    trajectory_segments = planned["segments"]
    strokes_after = len(ordered)

    # Vista previa: los mismos contornos que va a trazar el robot.
    preview = vectorize_ops.render_black_strokes(ordered, crop_width, crop_height, thickness=2)
    svg = vectorize_ops.strokes_to_svg(ordered, crop_width, crop_height)

    stats = {
        **trajectory_stats,
        "width": crop_width,
        "height": crop_height,
        "portrait_ms": portrait_ms,
        "face_detected": face_detected,
        **portrait.get("lab", {}),
    }
    if ai_meta:
        stats["ai"] = ai_meta
    estimated = trajectory_stats.get("est_total_seconds")
    notes = {
        "05-trazos.png": f"Línea central, antes de recortar por tiempo. {strokes_before} trazos.",
        "06-vector.png": (
            f"Lo que ve el visitante y dibuja el robot. {strokes_after} trazos, "
            f"estimado {estimated} s."
        ),
    }

    return {
        "preview": encode_data_url(preview),
        "svg": svg,
        "strokes": [
            {"points": [[float(x), float(y)] for x, y in stroke]} for stroke in ordered
        ],
        "segments": trajectory_segments,
        "stats": stats,
        # Para encimar en pantalla dos versiones del mismo retrato.
        "anchor": framing.face_anchor(preview, FACE_MODEL),
        "caption_top": caption_top,
        "archive": {
            "images": {
                "01-original.jpg": image,
                "04-tinta.png": mask,
                "05-trazos.png": before,
                "06-vector.png": preview,
                **stages,
            },
            "info": {
                "model": (ai_meta or {}).get("model") or (ai_meta or {}).get("provider"),
                "ai_seconds": (ai_meta or {}).get("seconds"),
                "strokes_before": strokes_before,
                "strokes_after": strokes_after,
                "estimated_seconds": estimated,
                "notes": notes,
            },
        },
    }


def build_photo_sketches(
    image,
    params: SketchParams,
    traits: list[str] | None = None,
) -> dict[str, dict]:
    """Foto -> un boceto por estilo, con una sola consulta a la IA.

    Si no hay red, no hay key o el modelo falla, queda solo el del XDoG y la
    cabina sigue funcionando: un boceto peor es mejor que una pantalla de error
    delante del visitante.
    """
    if not params.use_ai:
        return {DEFAULT_STYLE: build_sketch(image, params)}
    try:
        drawings = providers.generate_drawings(image, models_dir=MODELS_DIR, traits=traits)
    except providers.SketchProviderError as exc:
        ai_health["problem"] = str(exc)
        robot_log.warning("el retrato salió sin IA: %s", exc)
        return {DEFAULT_STYLE: build_sketch(image, params, fallback_reason=str(exc))}
    ai_health["problem"] = ""
    return {style: build_sketch(image, params, drawing) for style, drawing in drawings.items()}


def build_saved_sketches(folder: str, params: SketchParams) -> dict[str, dict]:
    """Rehace los bocetos de una visita con el dibujo guardado, sin consultar a la IA."""
    saved = archive_ops.saved_drawing(folder)
    if saved is None:
        raise ValueError("esa visita no tiene un dibujo de la IA guardado")
    png, model = saved
    meta = {"provider": "archivo", "model": model, "seconds": 0, "reused": folder}
    try:
        drawings = providers.drawings_from_png(png, meta, {}, MODELS_DIR)
    except providers.SketchProviderError as exc:
        raise ValueError(f"ese dibujo guardado no se puede repetir: {exc}") from exc
    blank = np.full((8, 8, 3), 255, np.uint8)
    results = {style: build_sketch(blank, params, drawing) for style, drawing in drawings.items()}
    for result in results.values():
        # Ya está en el archivo: no se guarda otra copia.
        result.pop("archive", None)
    return results


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "models": renderer.health(),
        "models_dir": str(MODELS_DIR),
        "robot": robot.name,
    }


def _portrait_width_mm() -> float:
    """Ancho del retrato: el que llena la hoja enseñada sin pasarse de alto."""
    frame = getattr(robot, "frame", None)
    if frame is not None:
        return frame_ops.portrait_width_mm(frame, getattr(robot, "margin_mm", frame_ops.DEFAULT_MARGIN_MM))
    return sheet_ops.draw_width_mm(sheet_ops.DEFAULT)


def _store_archive(sketch_id: str, result: dict) -> None:
    """Saca las imágenes del resultado (no van en el JSON) y las deja en disco."""
    bundle = result.pop("archive", None)
    if not bundle:
        return
    try:
        archive_ops.save_visit(sketch_id, bundle["images"], bundle["info"])
    except Exception:
        robot_log.exception("no se pudo guardar el archivo de %s", sketch_id)


def _keep_sketch(result: dict) -> Sketch:
    """Guarda el boceto para poder mandarlo al robot, y sus imágenes en el archivo."""
    sketch_id = f"sk_{uuid.uuid4().hex[:10]}"
    _store_archive(sketch_id, result)
    sketch = Sketch(
        id=sketch_id,
        preview=result["preview"],
        svg=result["svg"],
        strokes=result["strokes"],
        segments=result["segments"],
        stats=result["stats"],
    )
    sketches.put(sketch_id, sketch)
    return sketch


@app.post("/api/sketch")
async def create_sketch(payload: SketchRequest) -> dict:
    try:
        image = decode_data_url(payload.image)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    save_raw_capture(image)
    image = fit_max_side(image)
    # La hoja enseñada manda en el tamaño: el retrato se genera al ancho que
    # luego ocupa en el papel y el robot casi no tiene que escalarlo.
    payload.params.target_width_mm = _portrait_width_mm()
    try:
        if payload.source == "ink":
            result = await run_in_threadpool(
                build_sketch,
                image,
                payload.params,
                source=payload.source,
                caption=payload.caption,
                frame_ratio=payload.frame_ratio,
            )
            results = {DEFAULT_STYLE: result}
        else:
            folder = None
            if payload.reuse and payload.params.use_ai and not payload.traits:
                folder = await run_in_threadpool(archive_ops.find_photo, image)
            if folder is not None:
                results = await run_in_threadpool(build_saved_sketches, folder, payload.params)
            else:
                results = await run_in_threadpool(
                    build_photo_sketches, image, payload.params, payload.traits
                )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Error generando el boceto: {exc}") from exc

    return _sketch_reply(results, payload.style)


def _sketch_reply(results: dict[str, dict], style: str) -> dict:
    ready = {}
    for name, result in results.items():
        sketch = _keep_sketch(result)
        ready[name] = {"id": sketch.id, "image": sketch.preview, **result}
    first = ready.pop(resolve_style(style), None) or ready.pop(DEFAULT_STYLE)
    # El otro estilo salió de la misma consulta: la pantalla lo enseña sin pedir nada.
    return {**first, "others": ready}


@app.post("/api/jobs")
async def create_job(payload: JobRequest) -> dict:
    if robot.name == "mg400" and getattr(robot, "frame", None) is None and not getattr(robot, "dry_run", False):
        # Sin esquinas mandaría las alturas viejas del `.env` y el lápiz se
        # clavaría en la mesa si esta cambió de altura.
        raise HTTPException(
            status_code=409,
            detail="falta calibrar la hoja: enseña las tres esquinas en el panel admin",
        )
    if not busy.active():
        _follow_stack(drawing=True)
    sketch = sketches.get(payload.sketch_id) if payload.sketch_id else None

    if sketch is None:
        if not payload.image:
            raise HTTPException(status_code=400, detail="Falta sketch_id o image")
        try:
            image = fit_max_side(decode_data_url(payload.image))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            params = SketchParams()
            params.target_width_mm = _portrait_width_mm()
            results = await run_in_threadpool(build_photo_sketches, image, params)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"Error generando el boceto: {exc}") from exc
        sketch = _keep_sketch(results[DEFAULT_STYLE])

    trajectory = Trajectory(
        segments=[
            Segment(type=item["type"], points=item["points"], moves=item.get("moves", []))
            for item in sketch.segments
        ],
        width_mm=float(sketch.stats.get("target_width_mm", 140.0)),
        height_mm=float(sketch.stats.get("height_mm", 0.0)),
    )
    estimated_seconds = float(sketch.stats.get("est_total_seconds", 0.0))
    job = Job(id=f"job_{uuid.uuid4().hex[:10]}", sketch_id=sketch.id, status="drawing")
    jobs.put(job.id, job)

    async def run() -> None:
        started = time.monotonic()
        robot_log.info(
            "%s: inicia con %s (boceto %s, %d segmentos, %.0f x %.0f mm)",
            job.id,
            robot.name,
            sketch.id,
            len(trajectory.segments),
            trajectory.width_mm,
            trajectory.height_mm,
        )
        try:
            busy.enter()
            await robot.connect()

            async def on_progress(value: float, _segment: Segment) -> None:
                job.progress = value
                job.eta_seconds = remaining_eta_seconds(estimated_seconds, started)

            await robot.draw(trajectory, on_progress)
            if not getattr(robot, "_tip_landed", True):
                raise TimeoutError("el brazo no llegó al último punto del retrato")
            job.status = "done"
            job.progress = 1.0
            job.eta_seconds = 0.0
            activity_totals["done"] += 1
            elapsed = time.monotonic() - started
            motion = dict(getattr(robot, "motion_stats", {}))
            pose_reads = int(motion.get("pose_reads", 0))
            pose_avg_ms = 1000 * float(motion.get("pose_s", 0.0)) / max(1, pose_reads)
            robot_log.info(
                (
                    "%s: terminado en %.1f s; %s ordenes, %s subidas, %.0f mm dibujados, "
                    "estimado %.1f s; tinta %.1f s, pluma arriba %.1f s, cola %.1f s, "
                    "%s ordenes saltadas; %d pausas de mas de 0.5 s (%.1f s), "
                    "%d plazos agotados; %d lecturas de pose, media %.0f ms, maxima %.0f ms"
                ),
                job.id,
                elapsed,
                sketch.stats.get("orders", "?"),
                sketch.stats.get("lifts", "?"),
                float(sketch.stats.get("draw_length_mm", 0.0)),
                estimated_seconds,
                float(motion.get("draw_s", 0.0)),
                float(motion.get("air_s", 0.0)),
                float(motion.get("queue_s", 0.0)),
                int(motion.get("skipped_orders", 0)),
                int(motion.get("long_waits", 0)),
                float(motion.get("long_wait_s", 0.0)),
                int(motion.get("timeouts", 0)),
                pose_reads,
                pose_avg_ms,
                1000 * float(motion.get("pose_max_s", 0.0)),
            )
            try:
                archive_ops.record_job(
                    sketch.id,
                    {
                        "id": job.id,
                        "seconds": round(elapsed, 1),
                        "estimated_seconds": round(estimated_seconds, 1),
                        "speed_factor": getattr(robot, "speed_factor", None),
                        "global_speed": getattr(robot, "global_speed", None),
                        "pipeline": getattr(robot, "pipeline", None),
                        "motion": motion,
                    },
                )
            except Exception:  # noqa: BLE001 - el archivo no detiene la cabina
                robot_log.warning("%s: no se guardo el registro en el archivo", job.id, exc_info=True)
        except DrawCancelled:
            await _mark_cancelled(job)
        except Exception as exc:  # noqa: BLE001
            if getattr(robot, "_cancel", False):
                await _mark_cancelled(job)
            else:
                job.status = "error"
                job.error = str(exc)
                activity_totals["error"] += 1
                robot_log.exception(
                    "%s: fallo al %.1f%% tras %.1f s",
                    job.id,
                    job.progress * 100,
                    time.monotonic() - started,
                )
        finally:
            job.finished_at = time.time()
            _count_sheet(job)
            busy.leave()

    asyncio.create_task(run())
    return {
        "job_id": job.id,
        "sketch_id": sketch.id,
        "status": job.status,
        "est_seconds": round(estimated_seconds, 1),
        "stats": sketch.stats,
    }


@app.post("/api/jobs/cancel")
async def cancel_active_job() -> dict:
    """Corta el dibujo en curso. Lo usa la cabina y el panel, sin PIN."""
    if not busy.active():
        return {"cancelled": False}
    for job in jobs.latest(40):
        if job.status in {"drawing", "queued"}:
            job.error = "cancelado"
            break
    cancel = getattr(robot, "cancel", None)
    if cancel is not None:
        await cancel()
    return {"cancelled": True}


class PinRequest(BaseModel):
    pin: str


class ServerUrlRequest(BaseModel):
    base_url: str = Field(min_length=1, max_length=300)


class ServerEnrollRequest(BaseModel):
    password: str = Field(min_length=8, max_length=64)


class AdminCommand(BaseModel):
    action: str
    axis: str | None = None
    mm: float | None = None
    value: int | None = None
    on: bool | None = None
    index: int | None = None
    status: int | None = None
    weight: float | None = None
    inertia: float | None = None
    x: float | None = None
    y: float | None = None
    z: float | None = None
    r: float | None = None
    speed: int | None = None
    j4: float | None = None
    # Una vez que se aprieta un botón en modo Continuo.
    gesture: int | None = None


def _admin_pin() -> str:
    raw = os.environ.get("ADMIN_PIN", "").strip()
    if raw:
        return raw
    from app.robot.client import _setting

    return _setting("ADMIN_PIN", "2026") or "2026"


def _require_admin(x_admin_token: str | None) -> None:
    if not token_ok(x_admin_token or ""):
        raise HTTPException(status_code=401, detail="hace falta el pin")


def _first_number(value: str) -> float | None:
    cleaned = value.replace("{", " ").replace("}", " ").replace("[", " ").replace("]", " ")
    for chunk in cleaned.replace(",", " ").split():
        try:
            return float(chunk)
        except ValueError:
            continue
    return None


@app.post("/api/admin/unlock")
def admin_unlock(body: PinRequest, request: Request) -> dict:
    if remote.is_remote(request):
        return {"token": remote.unlock(body.pin.strip())}
    if not pin_ok(body.pin.strip(), _admin_pin()):
        raise HTTPException(status_code=401, detail="pin incorrecto")
    return {"token": issue_token()}


_last_live: dict = {}


def _feedback_fields(feedback: dict) -> dict:
    """Modo, pose y bits que ya vienen en el paquete del puerto 30004."""
    return {
        "connected": True,
        "source": "feedback",
        "mode": int(feedback["mode"]),
        "mode_label": mode_label(int(feedback["mode"])),
        "pose": [float(value) for value in feedback["pose"]][:4],
        "angles": [float(value) for value in feedback["angles"]][:4],
        "di_bits": int(feedback["di_bits"]),
        "do_bits": int(feedback["do_bits"]),
    }


def _remember_live(snapshot: dict) -> None:
    """Lo último bueno, para no preguntar el dashboard mientras se dibuja."""
    kept = ("pose", "angles", "alarms", "alarm_text", "di_bits", "do_bits")
    _last_live.clear()
    _last_live.update({key: snapshot[key] for key in kept if key in snapshot})


def _stack_status() -> dict:
    try:
        stack = stack_ops.load(_simulated())
    except StackError as exc:
        return {"stack": None, "stack_error": str(exc)}
    return {"stack": None if stack is None else stack.summary()}


@app.post("/api/admin/stack")
async def admin_stack(
    body: dict = Body(...),
    x_admin_token: str | None = Header(default=None),
) -> dict:
    """Registra la pila de hojas, la recarga, corrige la cuenta o mide el grueso."""
    _require_admin(x_admin_token)
    remote.claim(x_admin_token)
    if busy.active():
        raise HTTPException(status_code=409, detail="el robot está dibujando")
    action = str(body.get("action") or "")
    try:
        if action == "off":
            stack = None
        elif action == "start":
            stack = stack_ops.start(body.get("sheets"), body.get("height_mm"))
        else:
            stack = _paper_stack()
            if stack is None:
                raise StackError("primero registra la pila")
            if action == "refill":
                stack = stack_ops.refill(stack, body.get("sheets"))
            elif action == "adjust":
                stack = stack_ops.adjust(stack, body.get("delta"))
            elif action == "measure":
                frame = getattr(robot, "frame", None)
                if frame is None:
                    raise StackError("primero enseña y guarda las tres esquinas")
                try:
                    pose = await robot.aligned_pose()  # type: ignore[attr-defined]
                except Exception as exc:  # noqa: BLE001
                    raise HTTPException(status_code=502, detail=str(exc)) from exc
                stack = stack_ops.measure(stack, frame, pose["x"], pose["y"], pose["z"])
            else:
                raise StackError("esa acción no existe")
    except StackError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        stack_ops.save(stack, _simulated())
    except OSError as exc:
        raise HTTPException(status_code=500, detail="no se pudo guardar la cuenta de hojas") from exc
    _follow_stack()
    return {"stack": None if stack is None else stack.summary()}


@app.get("/api/admin/status")
async def admin_status(x_admin_token: str | None = Header(default=None)) -> dict:
    _require_admin(x_admin_token)
    snapshot: dict = {
        "backend": robot.name,
        "busy": busy.active(),
        "connected": False,
        "frame": booth_from_client(robot),
        "calibration": _calibration_of(getattr(robot, "frame", None), getattr(robot, "margin_mm", None)),
        "sheets": sheet_ops.catalog(),
        **_stack_status(),
        "ai_problem": ai_health["problem"],
        "j4_fixed": getattr(robot, "j4_fixed", None),
        "j4_model": getattr(robot, "r_model", None),
    }
    if robot.name != "mg400":
        snapshot["detail"] = "el backend está en simulador"
        return snapshot
    get_feedback = getattr(robot, "feedback_status", None)
    feedback = None
    if get_feedback is not None:
        try:
            feedback = get_feedback()
        except Exception:  # noqa: BLE001 - sin feedback se sondea como antes
            feedback = None
    if snapshot["busy"]:
        # El dashboard no se toca mientras se dibuja: un GetErrorID en cada
        # sondeo competía con la espera de llegada y frenaba el trazo.
        if feedback is not None:
            snapshot.update(_feedback_fields(feedback))
        else:
            snapshot.update(_last_live)
            pose = getattr(robot, "last_pose", None)
            snapshot.update(
                {
                    "connected": True,
                    "mode": 7,
                    "mode_label": mode_label(7),
                    "pose": [round(value, 2) for value in pose] if pose else snapshot.get("pose", []),
                }
            )
        if "alarms" in _last_live:
            snapshot["alarms"] = _last_live["alarms"]
            snapshot["alarm_text"] = _last_live.get("alarm_text", "")
        return snapshot
    if feedback is not None:
        # Paquete del 30004 fresco (cada 8 ms): modo, pose y articulaciones
        # sin mandar nada. Solo faltan las alarmas, que no vienen en él.
        snapshot.update(_feedback_fields(feedback))
        try:
            _, error_value = await robot.ask("GetErrorID()")  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            snapshot["detail"] = str(exc)
            return snapshot
        snapshot.update(
            {
                "alarms": error_value,
                "alarm_text": describe_alarms(error_value),
            }
        )
        _remember_live(snapshot)
        return snapshot
    try:
        _, mode_value = await robot.ask("RobotMode()")  # type: ignore[attr-defined]
        _, pose_value = await robot.ask("GetPose()")  # type: ignore[attr-defined]
        _, angle_value = await robot.ask("GetAngle()")  # type: ignore[attr-defined]
        _, error_value = await robot.ask("GetErrorID()")  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001
        snapshot["detail"] = str(exc)
        return snapshot
    mode = _first_number(mode_value)
    pose = _numbers(pose_value)[:4]
    snapshot.update(
        {
            "connected": True,
            "source": "sondeo",
            "mode": int(mode) if mode is not None else None,
            "mode_label": mode_label(int(mode)) if mode is not None else "",
            "pose": pose if len(pose) == 4 else [],
            "angles": _numbers(angle_value)[:4],
            "alarms": error_value,
            "alarm_text": describe_alarms(error_value),
        }
    )
    _remember_live(snapshot)
    return snapshot


def _saved_frame() -> Frame | None:
    """Las esquinas en disco, para comparar cuando el panel sale del simulador."""
    try:
        saved = load_booth() or {}
        return Frame.from_dict(saved["corners"]) if saved.get("corners") else None
    except (BoothError, FrameError):
        return None


@app.post("/api/admin/settings")
def admin_settings(
    body: dict = Body(...),
    x_admin_token: str | None = Header(default=None),
) -> dict:
    """Guarda la hoja, las alturas y la IP. El `.env` deja de mandar en el próximo arranque."""
    global robot
    _require_admin(x_admin_token)
    remote.claim(x_admin_token)
    if busy.active():
        raise HTTPException(status_code=409, detail="el robot está dibujando")
    try:
        booth = parse_booth(body)
    except BoothError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if simulated_only():
        # Desde aquí tampoco se abre un socket al brazo, aunque elijan MG400.
        booth.backend = "mock"
    stack = None
    if booth.backend == "mg400":
        # Las esquinas nuevas se tomaron sobre la pila de ahora, no la de antes.
        try:
            stack = stack_ops.load(booth.dry_run)
            if stack is not None:
                before = getattr(robot, "frame", None)
                if robot.name != "mg400":
                    before = _saved_frame()
                stack = stack_ops.retaught(stack, before, booth.frame)
        except StackError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    if booth.backend == "mock":
        robot = MockRobotClient()
    elif getattr(robot, "name", "") == "mg400":
        apply_booth(robot, booth)  # type: ignore[arg-type]
    else:
        robot = client_from_booth(booth.as_dict())
    try:
        write_booth(booth)
        if stack is not None:
            stack_ops.save(stack, booth.dry_run)
    except OSError as exc:
        raise HTTPException(status_code=500, detail="no se pudo guardar la cabina") from exc
    return booth.as_dict()


@app.post("/api/admin/command")
async def admin_command(
    body: AdminCommand,
    x_admin_token: str | None = Header(default=None),
) -> dict:
    _require_admin(x_admin_token)
    remote.claim(x_admin_token, body.action, moving=bool(body.axis))
    if robot.name != "mg400":
        raise HTTPException(status_code=409, detail="el backend está en simulador")
    if body.action == "j4home":
        if busy.active():
            raise HTTPException(status_code=409, detail="el robot está dibujando")
        try:
            if body.j4 is not None:
                robot.set_j4(float(body.j4))  # type: ignore[attr-defined]
            clear = getattr(robot, "clear_pad_j4", None)
            if callable(clear):
                clear()
            await robot.prepare_motion(None)  # type: ignore[attr-defined]
            corrected = await robot.ensure_j4(lift=False)  # type: ignore[attr-defined]
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        angle = float(getattr(robot, "j4_fixed", -50.0))
        value = f"J4 en {angle:.1f}" if corrected else f"J4 ya estaba en {angle:.1f}"
        return {"command": "j4home", "code": 0, "value": value}
    if body.action in {"hold", "holdstop"}:
        if body.gesture is None or (body.action == "hold" and body.axis not in HOLD_AXES):
            raise HTTPException(status_code=409, detail="movimiento continuo mal pedido")
        if body.action == "hold" and busy.active():
            raise HTTPException(status_code=409, detail="el robot está dibujando")
        try:
            if body.action == "holdstop":
                await robot.hold_stop(body.gesture)  # type: ignore[attr-defined]
                return {"command": "", "code": 0, "value": ""}
            command = await robot.hold_step(  # type: ignore[attr-defined]
                body.axis, float(body.speed or 10), body.gesture
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"command": command or "", "code": 0, "value": ""}
    if body.action == "pad":
        if busy.active():
            raise HTTPException(status_code=409, detail="el robot está dibujando")
        try:
            command = await robot.pad_nudge(  # type: ignore[attr-defined]
                float(body.x or 0),
                float(body.y or 0),
                float(body.z or 0),
                float(body.j4 or 0),
                int(body.speed or 20),
                mm=body.mm,
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"command": command or "", "code": 0, "value": ""}
    if body.action == "padstop":
        # Parar el control no debe cortar un dibujo ni devolver la muñeca a -50.
        if busy.active():
            return {"command": "Stop()", "code": 0, "value": "ocupado"}
        try:
            code, value = await robot.pad_stop()  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        if code != 0:
            raise HTTPException(status_code=502, detail=f"Stop() devolvio {code} {value}".strip())
        return {"command": "Stop()", "code": code, "value": value}
    try:
        payload = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        if body.action in {"movl", "movj", "jump"} and body.x is not None and body.y is not None:
            payload["r"] = robot.r_for(float(body.x), float(body.y))  # type: ignore[attr-defined]
        command, is_move, prepare = plan(body.action, payload, busy=busy.active())
        rate = rate_for(body.action, payload) if prepare else None
    except AdminOpError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        if body.action == "step" and (body.axis or "")[:1] in {"X", "Y"}:
            # RelMovL deja R igual y entonces J4 gira con la base. Un MovL
            # absoluto con el R calculado mueve en X/Y sin tocar la muñeca.
            _, pose_value = await robot.ask("GetPose()")  # type: ignore[attr-defined]
            pose = _numbers(pose_value)[:3]
            if len(pose) < 3:
                raise HTTPException(status_code=502, detail="no se pudo leer la pose para el paso")
            size = float(body.mm or 0.0) * (1 if (body.axis or "").endswith("+") else -1)
            x, y, z = pose
            if body.axis.startswith("X"):  # type: ignore[union-attr]
                x += size
            else:
                y += size
            command = robot.movl_command(x, y, z, rate or 20)  # type: ignore[attr-defined]
        if body.action == "arc":
            # Arco de prueba de 40 mm en +X desde donde esté la punta: medio
            # punto a 20 mm y final a 40 mm, a la misma altura.
            pose = await _live_pose()
            x, y, z = pose[0], pose[1], pose[2]
            x1, y1 = x + 20.0, y
            x2, y2 = x + 40.0, y
            command = (
                f"Arc({x1:.3f},{y1:.3f},{z:.3f},{robot.r_for(x1, y1):.3f},"  # type: ignore[attr-defined]
                f"{x2:.3f},{y2:.3f},{z:.3f},{robot.r_for(x2, y2):.3f})"  # type: ignore[attr-defined]
            )
        if body.action == "square":
            # Cuadrado de 30 mm con cuatro MovL alrededor de la punta.
            pose = await _live_pose()
            x, y, z = pose[0], pose[1], pose[2]
            speed = rate or 20
            legs = [(x + 30.0, y), (x + 30.0, y + 30.0), (x, y + 30.0), (x, y)]
            if prepare:
                await robot.prepare_motion(rate)  # type: ignore[attr-defined]
            sent = 0
            for leg_x, leg_y in legs:
                leg = (
                    f"MovL({leg_x:.3f},{leg_y:.3f},{z:.3f},"
                    f"{robot.r_for(leg_x, leg_y):.3f},"  # type: ignore[attr-defined]
                    f"SpeedL={speed},AccL={speed},CP=1)"
                )
                code, value = await robot.ask(leg, move=True)  # type: ignore[attr-defined]
                if code != 0:
                    raise HTTPException(
                        status_code=502, detail=f"{leg} devolvio {code} {value}".strip()
                    )
                sent += 1
            return {"command": "Cuadrado(30mm)", "code": 0, "value": f"{sent}/4 tramos"}
        if prepare:
            await robot.prepare_motion(rate)  # type: ignore[attr-defined]
        code, value = await robot.ask(command, move=is_move)  # type: ignore[attr-defined]
        if code == 0 and (
            (body.action == "jog" and not body.axis) or (body.action == "drag" and not body.on)
        ):
            # El jog cartesiano y el arrastre a mano giran J4. Al soltar se
            # devuelve a su valor en el sitio, antes de guardar una esquina.
            # El ángulo que hubiera dejado el control ya no vale.
            clear = getattr(robot, "clear_pad_j4", None)
            if callable(clear):
                clear()
            await asyncio.sleep(0.3)
            try:
                await robot.ensure_j4(lift=False)  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001 - la orden ya se cumplió
                robot_log.warning("no se pudo devolver J4 tras %s", command, exc_info=True)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if code != 0:
        raise HTTPException(status_code=502, detail=f"{command} devolvio {code} {value}".strip())
    return {"command": command, "code": code, "value": value}


def _calibration_of(frame: Frame | None, margin_mm: float | None) -> dict | None:
    if frame is None:
        return None
    return frame_ops.summary(frame, frame_ops.DEFAULT_MARGIN_MM if margin_mm is None else float(margin_mm))


def _apply_j4(body: dict) -> None:
    """La muñeca de la calibración, si el formulario la manda. Si no, se queda la guardada."""
    if body.get("j4") is None:
        return
    setter = getattr(robot, "set_j4", None)
    if not callable(setter):
        return
    try:
        setter(float(body["j4"]))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail="J4 tiene que ser un número") from exc


def _frame_from_body(body: dict) -> Frame | None:
    """Las esquinas del formulario (todavía sin guardar) o, si no vienen, las guardadas."""
    corners = body.get("corners")
    if corners is None:
        return getattr(robot, "frame", None)
    try:
        return Frame.from_dict(corners)
    except FrameError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/admin/calibration")
def admin_calibration(
    body: dict = Body(...),
    x_admin_token: str | None = Header(default=None),
) -> dict:
    """Medida, orientación, caja del retrato y avisos de unas esquinas, sin guardarlas."""
    _require_admin(x_admin_token)
    frame = _frame_from_body(body)
    if frame is None:
        raise HTTPException(status_code=409, detail="faltan esquinas: enseña las tres")
    margin = body.get("margin_mm", frame_ops.DEFAULT_MARGIN_MM)
    try:
        return frame_ops.summary(frame, float(margin))
    except (FrameError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/admin/pose")
async def admin_pose(x_admin_token: str | None = Header(default=None)) -> dict:
    """Pose fresca en el usuario y la herramienta de la cabina, para tomar una esquina."""
    _require_admin(x_admin_token)
    if robot.name != "mg400":
        raise HTTPException(status_code=409, detail="el backend está en simulador")
    try:
        return await robot.aligned_pose()  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/admin/goto")
async def admin_goto(
    body: dict = Body(...),
    x_admin_token: str | None = Header(default=None),
) -> dict:
    """Lleva el brazo a una esquina o al centro. Viaja con el lápiz arriba y baja al plano."""
    _require_admin(x_admin_token)
    remote.claim(x_admin_token)
    if robot.name != "mg400":
        raise HTTPException(status_code=409, detail="el backend está en simulador")
    if busy.active():
        raise HTTPException(status_code=409, detail="el robot está dibujando")
    _apply_j4(body)
    try:
        lift = float(body.get("lift_mm", getattr(robot, "lift_mm", frame_ops.DEFAULT_LIFT_MM)))
        speed = body.get("speed")
        point = body.get("point")
        if isinstance(point, dict):
            # Una esquina suelta, antes de tener las tres.
            x, y, z = float(point["x"]), float(point["y"]), float(point["z"])
            r = float(point.get("r", 0.0))
            if (x * x + y * y) ** 0.5 > frame_ops.REACH_MAX_MM:
                raise HTTPException(status_code=409, detail="ese punto queda fuera del alcance del brazo")
        else:
            frame = _frame_from_body(body)
            if frame is None:
                raise HTTPException(status_code=409, detail="faltan esquinas: enseña las tres")
            errors, _ = frame_ops.reach_report(frame)
            if errors:
                raise HTTPException(status_code=409, detail=errors[0])
            x, y, z, _r = frame.named(str(body.get("corner") or ""))
            z -= _follow_stack(frame)
        # R lo calcula el cliente para que J4 se quede en -50; la R enseñada no se usa.
        r = robot.r_for(x, y)  # type: ignore[attr-defined]
    except (FrameError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        await robot.visit(x, y, z, r, None if speed is None else int(speed), lift=lift)  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"corner": body.get("corner"), "x": x, "y": y, "z": z, "r": r}


@app.post("/api/admin/area")
async def admin_area(
    body: dict = Body(default_factory=dict),
    x_admin_token: str | None = Header(default=None),
) -> dict:
    """Recorre un rectángulo con el lápiz arriba.

    Sin `sheet`, es el borde de las esquinas enseñadas. Con `sheet` (a5, a4…),
    es el marco de esa hoja estándar, centrado en las mismas esquinas, para ver
    el tamaño real sobre la mesa.
    """
    _require_admin(x_admin_token)
    remote.claim(x_admin_token)
    if robot.name != "mg400":
        raise HTTPException(status_code=409, detail="el backend está en simulador")
    if busy.active():
        raise HTTPException(status_code=409, detail="el robot está dibujando")
    _apply_j4(body)
    frame = _frame_from_body(body)
    if frame is None:
        raise HTTPException(status_code=409, detail="primero enseña y guarda las tres esquinas")
    sheet_name = str(body.get("sheet") or "").strip().lower()
    if sheet_name and sheet_name != sheet_ops.LIBRE:
        if not sheet_ops.known(sheet_name):
            raise HTTPException(status_code=409, detail="esa hoja no existe")
        width, height = sheet_ops.place_mm(sheet_name)
        label = sheet_ops.label(sheet_name)
        blocked = frame_ops.outline_block(frame, width, height)
        if blocked:
            raise HTTPException(status_code=409, detail=blocked)
    else:
        width, height = frame.width, frame.height
        label = "la hoja enseñada"
    saved_frame = getattr(robot, "frame", None)
    saved_lift = float(getattr(robot, "lift_mm", frame_ops.DEFAULT_LIFT_MM))
    saved_margin = float(getattr(robot, "margin_mm", frame_ops.DEFAULT_MARGIN_MM))
    try:
        lift = float(body.get("lift_mm", saved_lift))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail="la altura del lápiz no es un número") from exc
    _follow_stack(frame)
    robot.set_frame(frame, lift, saved_margin)  # type: ignore[attr-defined]
    try:
        await robot.mark_area(width, height)  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        robot.set_frame(saved_frame, saved_lift, saved_margin)  # type: ignore[attr-defined]
    return {
        "width_mm": round(width, 1),
        "height_mm": round(height, 1),
        "label": label,
        "sheet": sheet_name or None,
    }


@app.post("/api/admin/test-draw")
async def admin_test_draw(
    body: dict = Body(default_factory=dict),
    x_admin_token: str | None = Header(default=None),
) -> dict:
    """Escribe SYSCOM en el centro de la hoja enseñada, para probar la calibración."""
    _require_admin(x_admin_token)
    remote.claim(x_admin_token)
    if robot.name != "mg400":
        raise HTTPException(status_code=409, detail="el backend está en simulador")
    if busy.active():
        raise HTTPException(status_code=409, detail="el robot está dibujando")
    _apply_j4(body)
    frame = _frame_from_body(body)
    if frame is None:
        raise HTTPException(status_code=409, detail="primero enseña y guarda las tres esquinas")
    try:
        margin = float(body.get("margin_mm", getattr(robot, "margin_mm", frame_ops.DEFAULT_MARGIN_MM)))
        lift = float(body.get("lift_mm", getattr(robot, "lift_mm", frame_ops.DEFAULT_LIFT_MM)))
        trajectory = syscom_trajectory(frame.width, frame.height, margin)
        # La prueba sale con lo que está en pantalla, aunque no se haya guardado.
        saved_pace = {name: getattr(robot, name, None) for name in ("speed_factor", "speed_travel", "cp_draw")}
        pace = dict(saved_pace)
        if body.get("speed_factor") is not None:
            speed = int(body["speed_factor"])
            if not 1 <= speed <= 100:
                raise ValueError("la velocidad del trazo va de 1 a 100")
            pace.update(speed_factor=speed, speed_travel=min(100, speed * 2))
        if body.get("cp_draw") is not None:
            pace["cp_draw"] = int(body["cp_draw"])
            if not 0 <= pace["cp_draw"] <= 100:
                raise ValueError("el suavizado va de 0 a 100")
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    saved_frame = getattr(robot, "frame", None)
    saved_lift = float(getattr(robot, "lift_mm", frame_ops.DEFAULT_LIFT_MM))
    saved_margin = float(getattr(robot, "margin_mm", frame_ops.DEFAULT_MARGIN_MM))
    _follow_stack(frame, drawing=True)
    job = Job(id=f"job_{uuid.uuid4().hex[:10]}", sketch_id="prueba-syscom", status="drawing")
    jobs.put(job.id, job)

    async def run() -> None:
        robot.set_frame(frame, lift, margin)  # type: ignore[attr-defined]
        for name, value in pace.items():
            setattr(robot, name, value)
        try:
            busy.enter()

            async def on_progress(value: float, _segment: Segment) -> None:
                job.progress = value

            await robot.draw(trajectory, on_progress, sheet_mm=True)  # type: ignore[attr-defined]
            if not getattr(robot, "_tip_landed", True):
                raise TimeoutError("el brazo no llegó al último punto del retrato")
            job.status = "done"
            job.progress = 1.0
            activity_totals["done"] += 1
        except DrawCancelled:
            await _mark_cancelled(job)
        except Exception as exc:  # noqa: BLE001
            if getattr(robot, "_cancel", False):
                await _mark_cancelled(job)
            else:
                job.status = "error"
                job.error = str(exc)
                activity_totals["error"] += 1
                robot_log.exception("prueba SYSCOM: %s", exc)
        finally:
            job.finished_at = time.time()
            robot.set_frame(saved_frame, saved_lift, saved_margin)  # type: ignore[attr-defined]
            for name, value in saved_pace.items():
                setattr(robot, name, value)
            _count_sheet(job)
            busy.leave()

    asyncio.create_task(run())
    return {"job_id": job.id, "text": "SYSCOM"}


@app.get("/api/admin/archive")
def admin_archive(x_admin_token: str | None = Header(default=None)) -> dict:
    """Visitas guardadas en disco, de la más reciente a la más vieja."""
    _require_admin(x_admin_token)
    return {"visits": archive_ops.list_visits()}


@app.get("/api/admin/drawings")
def admin_drawings(x_admin_token: str | None = Header(default=None)) -> dict:
    """Retratos de la IA que se pueden volver a dibujar sin consultarla."""
    _require_admin(x_admin_token)
    return {"drawings": archive_ops.list_drawings()}


@app.post("/api/admin/archive/{folder}/sketch")
async def admin_saved_sketch(folder: str, x_admin_token: str | None = Header(default=None)) -> dict:
    """Prepara un retrato guardado al tamaño de la hoja de ahora. No mueve el brazo."""
    _require_admin(x_admin_token)
    params = SketchParams()
    params.target_width_mm = _portrait_width_mm()
    try:
        results = await run_in_threadpool(build_saved_sketches, folder, params)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _sketch_reply(results, DEFAULT_STYLE)


@app.get("/api/admin/archive/{folder}/{filename}")
def admin_archive_image(
    folder: str,
    filename: str,
    token: str = Query(default=""),
    x_admin_token: str | None = Header(default=None),
) -> Response:
    """Una etapa del boceto. El `<img>` manda el token en la query."""
    _require_admin(x_admin_token or token)
    path = archive_ops.image_path(folder, filename)
    if path is None:
        raise HTTPException(status_code=404, detail="etapa no encontrada")
    media = "image/jpeg" if path.suffix == ".jpg" else "image/png"
    return Response(content=path.read_bytes(), media_type=media)


@app.get("/api/admin/server")
def admin_server(x_admin_token: str | None = Header(default=None)) -> dict:
    """URL y registro de esta cabina. La contraseña no se devuelve: no se guarda."""
    _require_admin(x_admin_token)
    identity = photoboot.load_identity()
    return {
        "base_url": identity["baseUrl"],
        "device_id": identity["deviceId"],
        "enrolled": photoboot.enrolled(),
    }


@app.post("/api/admin/server")
def admin_server_url(body: ServerUrlRequest, x_admin_token: str | None = Header(default=None)) -> dict:
    _require_admin(x_admin_token)
    try:
        identity = photoboot.save_base_url(body.base_url)
    except photoboot.PhotoBootError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"base_url": identity["baseUrl"], "device_id": identity["deviceId"], "enrolled": photoboot.enrolled()}


@app.post("/api/admin/server/enroll")
def admin_server_enroll(body: ServerEnrollRequest, x_admin_token: str | None = Header(default=None)) -> dict:
    """Registra la cabina. La contraseña viaja al servidor y no queda en disco."""
    _require_admin(x_admin_token)
    try:
        device_id = photoboot.enroll(body.password)
    except photoboot.PhotoBootError as exc:
        status = 401 if exc.code == "invalid_password" else 502
        if exc.http_code in {400, 401, 503}:
            status = exc.http_code
        detail = {
            "invalid_password": "La contraseña no es correcta.",
            "enroll_not_configured": "El servidor todavía no tiene contraseña de registro.",
            "validation_error": "La contraseña debe tener entre 8 y 64 caracteres.",
        }.get(exc.code or "", str(exc))
        raise HTTPException(status_code=status, detail=detail) from exc
    identity = photoboot.load_identity()
    return {"base_url": identity["baseUrl"], "device_id": device_id, "enrolled": True}


@app.get("/api/admin/activity")
def admin_activity(x_admin_token: str | None = Header(default=None)) -> dict:
    """Dibujos recientes, contadores del arranque y proveedor de IA, para la página admin."""
    _require_admin(x_admin_token)
    settings = providers.load_settings()
    return {
        "jobs": [
            {
                "job_id": job.id,
                "sketch_id": job.sketch_id,
                "status": job.status,
                "progress": round(job.progress, 3),
                "error": job.error,
                "created_at": job.created_at,
                "finished_at": job.finished_at,
            }
            for job in jobs.latest(20)
        ],
        "totals": dict(activity_totals),
        "provider": {
            "configured": settings.provider,
            "model": settings.model,
            "fallback_model": settings.fallback_model,
            "available": providers.available_providers(settings),
        },
    }


@app.delete("/api/admin/jobs")
def admin_clear_jobs(x_admin_token: str | None = Header(default=None)) -> dict:
    """Borra la bitácora ya cerrada. El dibujo en curso se queda."""
    _require_admin(x_admin_token)
    return {"removed": jobs.drop_settled()}


@app.get("/api/admin/sketches/{sketch_id}/preview")
def admin_sketch_preview(
    sketch_id: str,
    token: str = Query(default=""),
    x_admin_token: str | None = Header(default=None),
) -> Response:
    """Miniatura del boceto para la lista de actividad.

    El `<img>` del panel no puede mandar `X-Admin-Token`, así que aquí el
    token también vale como query param.
    """
    _require_admin(x_admin_token or token)
    sketch = sketches.get(sketch_id)
    if sketch is None:
        raise HTTPException(status_code=404, detail="boceto no encontrado")
    _, _, data = sketch.preview.partition(",")
    if not data:
        raise HTTPException(status_code=404, detail="el boceto no tiene imagen")
    try:
        payload = base64.b64decode(data)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="la imagen del boceto está corrupta") from exc
    return Response(content=payload, media_type="image/png")


def _numbers(value: str) -> list[float]:
    numbers: list[float] = []
    cleaned = value.replace("{", " ").replace("}", " ").replace("[", " ").replace("]", " ")
    for chunk in cleaned.replace(",", " ").split():
        try:
            numbers.append(float(chunk))
        except ValueError:
            continue
    return numbers


async def _live_pose() -> list[float]:
    """Pose cartesiana en vivo para las pruebas del panel. Falla si no se lee."""
    _, pose_value = await robot.ask("GetPose()")  # type: ignore[attr-defined]
    pose = _numbers(pose_value)[:4]
    if len(pose) < 4:
        raise HTTPException(status_code=502, detail="no se pudo leer la pose para la prueba")
    return pose


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado")
    return {
        "job_id": job.id,
        "sketch_id": job.sketch_id,
        "status": job.status,
        "progress": round(job.progress, 3),
        "eta_seconds": round(job.eta_seconds, 1),
        "error": job.error,
    }


serve_frontend(app)

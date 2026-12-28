"""Archivo de cada visita: la foto, la IA y el vector, fuera de git.

Una carpeta por boceto. El panel de depuración lee esas carpetas; no vuelve
a llamar al modelo.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

import cv2
import numpy as np

ARCHIVE_DIR = Path(__file__).resolve().parents[1] / "archive"

# Nombre, título y pie por defecto. El llamador puede afinar el pie.
STEPS: tuple[tuple[str, str, str], ...] = (
    ("01-original.jpg", "Foto original", "La foto tal como llegó de la cabina."),
    (
        "02-referencia.png",
        "Recorte",
        "Lo que se manda al modelo, con el rectángulo de la cara de la foto.",
    ),
    ("03-ia.png", "Modelo", "El dibujo que devolvió el modelo, sin tocar."),
    ("04-tinta.png", "Tinta", "Máscara: lo oscuro cuenta como línea."),
    (
        "05-trazos.png",
        "Trazos",
        "Línea central, antes de recortar por tiempo.",
    ),
    (
        "06-vector.png",
        "Vector",
        "Lo que ve el visitante y dibuja el robot.",
    ),
)

PHOTO_FILE = "01-original.jpg"
AI_FILE = "03-ia.png"
# Diferencia máxima (0-255) en miniatura. Volver a comprimir la misma foto da 1;
# entre fotos distintas del archivo, más de 150.
SAME_PHOTO = 3
STEP_FILES = {name for name, _, _ in STEPS}
_VISIT = re.compile(r"\d{8}_\d{6}_sk_[0-9a-f]{10}\Z")


def visit_name(sketch_id: str, now: float | None = None) -> str:
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
    return f"{stamp}_{sketch_id}"


def save_visit(
    sketch_id: str,
    images: dict[str, np.ndarray | bytes],
    info: dict,
) -> str:
    """Escribe la carpeta y devuelve su nombre. Lo que no llegó, no se inventa."""
    folder_name = visit_name(sketch_id)
    folder = ARCHIVE_DIR / folder_name
    folder.mkdir(parents=True, exist_ok=True)
    notes = info.get("notes") or {}
    written: list[dict[str, str]] = []
    for filename, title, note in STEPS:
        blob = images.get(filename)
        if blob is None:
            continue
        path = folder / filename
        if isinstance(blob, (bytes, bytearray)):
            path.write_bytes(blob)
        elif not cv2.imwrite(str(path), blob):
            continue
        written.append({"file": filename, "title": title, "note": str(notes.get(filename, note))})
    payload = {
        "id": sketch_id,
        "folder": folder_name,
        "created_at": time.time(),
        "model": info.get("model"),
        "ai_seconds": info.get("ai_seconds"),
        "strokes_before": info.get("strokes_before"),
        "strokes_after": info.get("strokes_after"),
        "estimated_seconds": info.get("estimated_seconds"),
        "steps": written,
    }
    (folder / "meta.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return folder_name


def record_job(sketch_id: str, job: dict) -> bool:
    """Agrega cómo fue el dibujo al meta.json de la visita. False si no hay carpeta."""
    if not ARCHIVE_DIR.is_dir() or not re.fullmatch(r"sk_[0-9a-f]{10}", sketch_id):
        return False
    folders = sorted(ARCHIVE_DIR.glob(f"*_{sketch_id}"), reverse=True)
    for folder in folders:
        meta_path = folder / "meta.json"
        if not meta_path.is_file():
            continue
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        if not isinstance(data, dict):
            return False
        data["job"] = job
        meta_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    return False


def list_visits() -> list[dict]:
    """Visitas más recientes primero. Una carpeta ilegible se salta."""
    if not ARCHIVE_DIR.is_dir():
        return []
    visits: list[dict] = []
    for folder in ARCHIVE_DIR.iterdir():
        meta_path = folder / "meta.json"
        if not folder.is_dir() or not meta_path.is_file():
            continue
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            data["folder"] = folder.name
            visits.append(data)
    visits.sort(key=lambda item: str(item.get("folder", "")), reverse=True)
    return visits


def _is_pair(data: bytes) -> bool:
    """¿Trae los dos estilos lado a lado? Los de antes eran un solo dibujo, vertical.

    Se abre la imagen: el modelo a veces manda JPEG aunque aquí se llame `.png`.
    """
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_REDUCED_GRAYSCALE_8)
    return image is not None and image.shape[1] > image.shape[0]


def list_drawings(limit: int = 40) -> list[dict]:
    """Dibujos de la IA que se pueden repetir, sin duplicados y del más nuevo al más viejo."""
    seen: set[bytes] = set()
    found: list[dict] = []
    for visit in list_visits():
        path = image_path(str(visit["folder"]), AI_FILE)
        if path is None:
            continue
        png = path.read_bytes()
        key = hashlib.sha256(png).digest()
        # Cada consulta deja una carpeta por estilo, con la misma imagen.
        if key in seen or not _is_pair(png):
            continue
        seen.add(key)
        found.append({"folder": visit["folder"], "file": AI_FILE, "created_at": visit.get("created_at")})
        if len(found) >= limit:
            break
    return found


def saved_drawing(folder: str) -> tuple[bytes, str] | None:
    """La imagen que devolvió la IA en esa visita y el modelo que la hizo."""
    path = image_path(folder, AI_FILE)
    if path is None:
        return None
    try:
        model = json.loads((path.parent / "meta.json").read_text(encoding="utf-8")).get("model")
    except (OSError, json.JSONDecodeError, AttributeError):
        model = None
    return path.read_bytes(), str(model or "")


def _thumbnail(image: np.ndarray) -> np.ndarray:
    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA).astype(np.int16)


def find_photo(image: np.ndarray) -> str | None:
    """La visita más nueva de esa misma foto que tenga dibujo de la IA."""
    if not ARCHIVE_DIR.is_dir():
        return None
    wanted = _thumbnail(image)
    for original in sorted(ARCHIVE_DIR.glob(f"*/{PHOTO_FILE}"), reverse=True):
        if not (original.parent / AI_FILE).is_file():
            continue
        photo = cv2.imdecode(np.frombuffer(original.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if photo is None or photo.shape[:2] != image.shape[:2]:
            continue
        if np.abs(_thumbnail(photo) - wanted).max() > SAME_PHOTO:
            continue
        saved = saved_drawing(original.parent.name)
        if saved is not None and _is_pair(saved[0]):
            return original.parent.name
    return None


def image_path(folder: str, filename: str) -> Path | None:
    """Ruta de una etapa, o None si el nombre no es de este archivo."""
    if _VISIT.fullmatch(folder) is None or filename not in STEP_FILES:
        return None
    root = ARCHIVE_DIR.resolve()
    path = (ARCHIVE_DIR / folder / filename).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None
    return path

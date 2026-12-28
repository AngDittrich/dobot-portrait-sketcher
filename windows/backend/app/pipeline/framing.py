"""Encuadre de retrato para un dibujo ya hecho: cabeza y hombros, en el marco de la foto."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

# YuNet reconoce mejor una cara de línea fina en pequeño: a 1024 px perdía dos
# de los cuatro dibujos de muestra, a 512 las encuentra todas.
DETECT_SIDE = 512
# El mismo zoom que lleva la foto antes de entrar al modelo de imagen.
FACE_WIDTHS = 2.6
# Del centro de la cara hacia arriba, en altos de cara, para que quepa el pelo.
HAIR = 0.95
# Franja que ocupa el rótulo, en anchos de dibujo (ver caption.py).
CAPTION_BAND = 0.17


def _largest_face(image: np.ndarray, model: Path) -> np.ndarray | None:
    """Fila de YuNet de la cara más grande, en px de la imagen: caja, ojos, nariz y boca."""
    if not model.exists():
        return None
    height, width = image.shape[:2]
    scale = min(1.0, DETECT_SIDE / max(height, width))
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    detector = cv2.FaceDetectorYN.create(
        str(model), "", (small.shape[1], small.shape[0]), 0.6, 0.3, 5000
    )
    _, faces = detector.detect(small)
    if faces is None or not len(faces):
        return None
    return max(faces, key=lambda f: f[2] * f[3])[:14] / scale


def find_face(image: np.ndarray, model: Path) -> tuple[float, float, float, float] | None:
    """Caja (x, y, ancho, alto) de la cara más grande, o None."""
    face = _largest_face(image, model)
    return None if face is None else tuple(float(value) for value in face[:4])  # type: ignore[return-value]


def face_anchor(image: np.ndarray, model: Path) -> tuple[float, float, float] | None:
    """Centro (x, y) y tamaño de los rasgos, para encimar dos dibujos de la misma persona.

    Sale de los ojos y la boca y no de la caja: la caja crece con el pelo, que
    cada método dibuja distinto.
    """
    face = _largest_face(image, model)
    if face is None:
        return None
    right_eye, left_eye, _nose, right_mouth, left_mouth = face[4:14].reshape(5, 2)
    eyes, mouth = (right_eye + left_eye) / 2.0, (right_mouth + left_mouth) / 2.0
    size = np.linalg.norm(left_eye - right_eye) + np.linalg.norm(mouth - eyes)
    center = (eyes + mouth) / 2.0
    return (float(center[0]), float(center[1]), float(size)) if size > 0 else None


def portrait_window(
    width: int,
    height: int,
    face: tuple[float, float, float, float],
    ratio: float,
) -> tuple[int, int, int, int]:
    """Recorte (x0, y0, x1, y1) que, con el rótulo debajo, mide `ratio` de ancho entre alto.

    Puede salirse del dibujo: en un marco apaisado la cara entera pesa más que
    llenar los lados, y lo que falta es papel en blanco.
    """
    x, y, face_w, face_h = face
    tall = max(0.2, 1.0 / ratio - CAPTION_BAND)
    center = y + face_h / 2.0
    whole_head = min(face_h * 2.0 * HAIR, float(height)) / tall
    crop_w = max(min(face_w * FACE_WIDTHS, float(width), height / tall), whole_head)
    crop_h = crop_w * tall
    left = x + (face_w - crop_w) / 2.0
    if crop_w <= width:
        left = min(max(0.0, left), width - crop_w)
    top = min(max(0.0, center - face_h * HAIR), height - crop_h)
    return round(left), round(top), round(left + crop_w), round(top + crop_h)


def zoom_portrait(image: np.ndarray, model: Path, ratio: float) -> np.ndarray | None:
    """Acerca el dibujo a cabeza y hombros. None si no se encontró una cara."""
    face = find_face(image, model)
    if face is None:
        return None
    height, width = image.shape[:2]
    x0, y0, x1, y1 = portrait_window(width, height, face, ratio)
    inside = image[y0:y1, max(0, x0) : min(width, x1)]
    return cv2.copyMakeBorder(
        inside, 0, 0, max(0, -x0), max(0, x1 - width), cv2.BORDER_CONSTANT, value=(255, 255, 255)
    )

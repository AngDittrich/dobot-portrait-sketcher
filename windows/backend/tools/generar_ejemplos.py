"""Pide a la IA los dibujos de ejemplo de cada profesión y accesorio.

Es una consulta por ejemplo y cada una trae Retrato y Anime. Primero hace uno
solo y pregunta antes de seguir. Lo que ya está guardado no se vuelve a pedir.
"""

from __future__ import annotations

import dataclasses
import sys
import webbrowser
from pathlib import Path

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app import photoboot
from app.pipeline import providers

SAMPLE = BACKEND.parent / "frontend" / "public" / "styles" / "retrato.jpg"
# Fuera del repo: son el material crudo, no lo que enseña la cabina.
TARGET = BACKEND.parents[2] / "ejemplos_ia"
TIMEOUT_S = 90.0
# Tope por corrida. Los 16 cuestan unos 0.55 USD.
MAX_USD = 1.0
# Lo que se cuenta por consulta si la respuesta no trae el costo.
ASSUMED_USD = 0.05


def _explain(error: str) -> str:
    if "HTTP 401" in error:
        return "El servidor no reconoce esta cabina. Regístrala otra vez en el panel, sección IA."
    if "HTTP 402" in error or "HTTP 403" in error:
        return "El servidor no tiene saldo, llegó a su límite o no tiene permiso para este modelo."
    if "HTTP 429" in error:
        return "Demasiadas consultas seguidas. Espera un minuto y vuelve a abrir este archivo."
    return "La IA no respondió bien. Puedes volver a intentarlo: lo ya hecho se conserva."


def _write_page(done: list[str]) -> Path:
    figures = "".join(
        f'<figure><img src="{trait}.png"><figcaption>{trait}</figcaption></figure>' for trait in done
    )
    page = TARGET / "ver_ejemplos.html"
    page.write_text(
        "<!doctype html><meta charset=utf-8><title>Ejemplos</title><style>"
        "body{font:16px sans-serif;display:grid;gap:16px;margin:16px;"
        "grid-template-columns:repeat(auto-fill,minmax(420px,1fr))}"
        "figure{margin:0}img{width:100%;border:1px solid #ccc}</style>" + figures,
        encoding="utf-8",
    )
    return page


def main() -> None:
    settings = dataclasses.replace(providers.load_settings(), timeout_s=TIMEOUT_S)
    if not photoboot.enrolled():
        raise SystemExit("Falta registrar la cabina en el servidor: panel, sección IA.")
    sample = cv2.imdecode(
        np.fromfile(str(SAMPLE), dtype=np.uint8), cv2.IMREAD_COLOR
    )
    if sample is None:
        raise SystemExit(f"No se pudo leer {SAMPLE}")
    reference, _ = providers.prepare_reference(sample)
    TARGET.mkdir(exist_ok=True)

    traits = list(providers.TRAIT_LINES)
    missing = [trait for trait in traits if not (TARGET / f"{trait}.png").exists()]
    print(f"Faltan {len(missing)} de {len(traits)} ejemplos. Se guardan en {TARGET}\n")
    spent = 0.0
    for trait in missing:
        if spent >= MAX_USD:
            print(f"Alto: esta corrida ya gastó {spent:.2f} USD.")
            break
        print(f"  {trait}...", end=" ", flush=True)
        try:
            png, meta = providers._request_image(
                settings, settings.model, reference, providers.build_prompt([trait], "right")
            )
        except providers.SketchProviderError as exc:
            print(f"falló.\n\n{_explain(str(exc))}\nDetalle: {exc}")
            break
        spent += float(meta.get("cost_usd") or ASSUMED_USD)
        (TARGET / f"{trait}.png").write_bytes(png)
        try:
            providers.split_pair(png)
            note = "listo"
        except providers.SketchProviderError:
            note = "guardado, pero no se distinguen los dos dibujos"
        print(f"{note} ({meta['seconds']} s)")

        done = [name for name in traits if (TARGET / f"{name}.png").exists()]
        page = _write_page(done)
        if len(done) == 1:
            webbrowser.open(page.as_uri())
            answer = input("\nSe abrió el primero. ¿Sigo con los demás? Escribe S y Enter: ")
            if answer.strip().lower() not in ("s", "si", "sí"):
                break
            print()

    done = [name for name in traits if (TARGET / f"{name}.png").exists()]
    print(f"\nHay {len(done)} de {len(traits)} ejemplos. Esta corrida gastó cerca de {spent:.2f} USD.")
    if done:
        webbrowser.open(_write_page(done).as_uri())


if __name__ == "__main__":
    main()

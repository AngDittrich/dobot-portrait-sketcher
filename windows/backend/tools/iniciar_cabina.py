"""Arranca la cabina con el robot simulado y abre el navegador."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
PORT = 8000
URL = f"http://localhost:{PORT}"


def _health() -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=1) as reply:
            return json.load(reply)
    except (OSError, ValueError):
        return None


def _abrir() -> None:
    for _ in range(120):
        if _health() is not None:
            print(f"\n  Cabina lista en {URL}")
            print("  Robot simulado: no se mueve ningún brazo.")
            print("  Para cerrarla, cierra esta ventana.\n")
            webbrowser.open(URL)
            return
        time.sleep(0.5)


def main() -> None:
    running = _health()
    if running is not None:
        if running.get("robot") != "mock":
            raise SystemExit("Ya hay una cabina abierta con el robot real. Ciérrala primero.")
        print(f"La cabina ya estaba abierta en {URL}")
        webbrowser.open(URL)
        return

    os.environ["ROBOT_SIMULADO"] = "1"
    # Cinco veces más rápido que el brazo, para no esperar dos minutos por prueba.
    os.environ.setdefault("ROBOT_TIME_SCALE", "0.2")
    os.chdir(BACKEND)
    sys.path.insert(0, str(BACKEND))
    from app.pipeline import providers
    from app.web import DIST

    if not (DIST / "index.html").is_file():
        raise SystemExit("Falta la pantalla compilada (windows/frontend/dist).")
    if not providers.load_settings().api_key:
        print("Sin clave de OpenRouter: el retrato sale con el método de respaldo.")
        print(f"Para usar la IA, pon la clave en {BACKEND / '.env'}")

    import uvicorn

    threading.Thread(target=_abrir, daemon=True).start()
    uvicorn.run("app.main:app", host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()

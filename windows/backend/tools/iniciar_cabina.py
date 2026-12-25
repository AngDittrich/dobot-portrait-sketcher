"""Arranca la cabina y abre el navegador.

Sin argumentos usa el robot simulado. Con `--robot` pide la IP del MG400.
"""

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


def _abrir(url: str, note: str) -> None:
    for _ in range(120):
        if _health() is not None:
            print(f"\n  Cabina lista en {url}")
            print(f"  {note}")
            print("  Para cerrarla, cierra esta ventana.\n")
            webbrowser.open(url)
            return
        time.sleep(0.5)


def _ya_abierta(real: bool) -> bool:
    """Una sola cabina a la vez, y nunca confundir la simulada con la real."""
    running = _health()
    if running is None:
        return False
    simulated = running.get("robot") == "mock"
    if real and simulated:
        raise SystemExit("La cabina simulada está abierta. Cierra su ventana y vuelve a abrir este archivo.")
    if not real and not simulated:
        raise SystemExit("Ya hay una cabina abierta con el robot real. Ciérrala primero.")
    print(f"La cabina ya estaba abierta en {URL}")
    webbrowser.open(URL)
    return True


def main() -> None:
    real = "--robot" in sys.argv[1:]
    if _ya_abierta(real):
        return

    if real:
        # Si quedaron en la consola, abrirían la simulada con el letrero de real.
        os.environ.pop("ROBOT_SIMULADO", None)
        os.environ.pop("ROBOT_TIME_SCALE", None)
    else:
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

    url, note = URL, "Robot simulado: no se mueve ningún brazo."
    if real:
        from tools.conectar_robot import ask_and_check

        if ask_and_check():
            note = "ROBOT REAL conectado. Si moviste la hoja o la pluma, vuelve a calibrar."
        else:
            url, note = f"{URL}/admin/calibracion", "ROBOT REAL conectado. Falta calibrar: entra con el PIN del panel."

    import uvicorn

    threading.Thread(target=_abrir, args=(url, note), daemon=True).start()
    uvicorn.run("app.main:app", host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()

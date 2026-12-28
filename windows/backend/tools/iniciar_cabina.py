"""Arranca la cabina y abre el navegador.

Sin argumentos usa el robot simulado. Con `--robot` pide la IP del MG400.
Con `--red` además deja entrar al celular desde la red local, con un PIN nuevo.
"""

from __future__ import annotations

import json
import os
import socket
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


def _direcciones() -> list[str]:
    """Las IP de esta PC que puede usar el celular. La del Wi-Fi con internet va primero."""
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            # No manda nada: solo pregunta por dónde saldría.
            probe.connect(("8.8.8.8", 9))
            found.append(str(probe.getsockname()[0]))
    except OSError:
        pass
    try:
        found += [str(item[4][0]) for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return [ip for ip in dict.fromkeys(found) if not ip.startswith(("127.", "169.254."))]


def _aviso_celular(pin: str) -> str:
    ips = _direcciones()
    if not ips:
        return "Esta PC no está en ninguna red: el celular no la va a encontrar."
    others = f" (si no abre, prueba {', '.join(ips[1:])})" if len(ips) > 1 else ""
    return (
        f"\n  PARA EL CELULAR, en el mismo Wi-Fi\n"
        f"    Dirección: {ips[0]}{others}\n"
        f"    PIN:       {pin}\n"
        f"    En navegador: http://{ips[0]}:{PORT}/admin/control\n"
        "  Si Windows pregunta por el acceso a la red, permite solo redes privadas.\n"
        "  El PARO del celular no sustituye al botón físico."
    )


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
    red = "--red" in sys.argv[1:]
    if red and _health() is not None:
        raise SystemExit("La cabina ya está abierta. Cierra su ventana y vuelve a abrir este archivo.")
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
    from app import photoboot
    from app.web import DIST

    if not (DIST / "index.html").is_file():
        raise SystemExit("Falta la pantalla compilada (windows/frontend/dist).")
    if not photoboot.enrolled():
        print("Cabina sin registrar en el servidor: el retrato sale con el método de respaldo.")
        print("Para usar la IA, regístrala en el panel, sección IA, con la contraseña de los tótems.")

    url, note = URL, "Robot simulado: no se mueve ningún brazo."
    if real:
        from tools.conectar_robot import ask_and_check

        if ask_and_check():
            note = "ROBOT REAL conectado. Si moviste la hoja o la pluma, vuelve a calibrar."
        else:
            url, note = f"{URL}/admin/calibracion", "ROBOT REAL conectado. Falta calibrar: entra con el PIN del panel."

    from app import remote

    # Si quedaron en la consola, abrirían la cabina a la red sin avisar.
    os.environ.pop(remote.FLAG, None)
    os.environ.pop(remote.PIN, None)
    if red:
        pin = remote.new_pin()
        os.environ[remote.FLAG] = "1"
        os.environ[remote.PIN] = pin
        note = f"{note}\n{_aviso_celular(pin)}"

    import uvicorn

    threading.Thread(target=_abrir, args=(url, note), daemon=True).start()
    uvicorn.run("app.main:app", host="0.0.0.0" if red else "127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()

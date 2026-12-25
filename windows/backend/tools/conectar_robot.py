"""Pregunta la IP del MG400 y revisa el enlace, sin mover el brazo.

Solo lee: modo, alarmas y posición. No habilita motores ni manda movimientos.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass

from app.robot import booth as booth_ops
from app.robot.mg400 import MG400Error, MG400Link

# Velocidad del primer dibujo, en porcentaje. Se cambia en Admin > Configuración.
FIRST_SPEED = 20


@dataclass
class Check:
    ok: bool
    lines: list[str]


def saved_host() -> str:
    """La última IP usada, o la de fábrica."""
    try:
        saved = booth_ops.load_booth() or {}
    except booth_ops.BoothError:
        saved = {}
    return str(saved.get("host") or booth_ops.DEFAULT_HOST)


def clean_host(text: str) -> str | None:
    """IPv4 sin espacios, o None si no lo es."""
    try:
        return str(ipaddress.IPv4Address(text.strip()))
    except ValueError:
        return None


def _my_address(host: str) -> str | None:
    """Con qué IP saldría esta PC hacia el robot. No manda nada por la red."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect((host, 9))
            return str(probe.getsockname()[0])
    except OSError:
        return None


def _network_hint(host: str) -> list[str]:
    mine = _my_address(host)
    group = host.rsplit(".", 1)[0]
    if mine and mine.rsplit(".", 1)[0] == group:
        return [
            f"Tu PC sí está en la misma red ({mine}).",
            "Revisa que el robot esté encendido, el cable en LAN1 y la IP correcta.",
        ]
    return [
        f"Tu PC sale con la IP {mine or 'desconocida'} y el robot está en la red {group}.x.",
        f"En Windows, pon al Ethernet una IP fija como {group}.100, máscara 255.255.255.0.",
    ]


def check(host: str, link_factory: Callable[..., MG400Link] = MG400Link) -> Check:
    """Abre el enlace, lee el estado y lo suelta."""
    try:
        link = link_factory(host, timeout_s=3.0)
    except OSError:
        return Check(False, [f"No contesta nadie en {host}.", *_network_hint(host)])
    try:
        mode = link.mode()
        x, y, z, _r = link.pose()
        lines = [f"Conectado. La punta está en X {x:.1f}, Y {y:.1f}, Z {z:.1f}."]
        if mode == 9:
            lines.append("El robot tiene una alarma. Revísala en Admin > Control antes de moverlo.")
        return Check(True, lines)
    except MG400Error as exc:
        return Check(
            False,
            [
                f"El robot contesta, pero rechaza las órdenes ({exc}).",
                "En DobotStudio Pro cámbialo a modo TCP/IP y luego desconéctate de ahí.",
            ],
        )
    except OSError:
        return Check(
            False,
            [
                "El robot abrió la conexión y la cerró.",
                "Cierra DobotStudio Pro y cualquier otro programa que lo esté usando.",
            ],
        )
    finally:
        link.close()


def remember(host: str) -> bool:
    """Guarda la IP sin tocar lo demás. Devuelve si ya hay esquinas."""
    try:
        saved = booth_ops.load_booth() or {}
    except booth_ops.BoothError as exc:
        raise SystemExit(f"{exc}\nMueve o corrige {booth_ops.PATH} y vuelve a abrir.") from exc
    fresh = {"speed_factor": FIRST_SPEED, "cp_draw": 100, "sheet": "carta"}
    try:
        booth = booth_ops.parse_booth({**fresh, **saved, "backend": "mg400", "host": host, "dry_run": False})
    except booth_ops.BoothError as exc:
        raise SystemExit(f"La calibración guardada no sirve: {exc}\nEstá en {booth_ops.PATH}") from exc
    booth_ops.write_booth(booth)
    return booth.corners is not None


def ask_and_check() -> bool:
    """Repite hasta que el robot conteste. Devuelve si la hoja ya está calibrada."""
    host = saved_host()
    print("\n  ROBOT REAL. Despeja la mesa y ten a la mano el paro de emergencia físico.\n")
    while True:
        typed = input(f"  IP del robot (Enter para {host}, S para salir): ").strip()
        if typed.lower() == "s":
            raise SystemExit("  No se conectó nada.")
        candidate = clean_host(typed or host)
        if candidate is None:
            print("  Esa IP no es válida. Ejemplo: 192.168.1.6\n")
            continue
        host = candidate
        print(f"  Buscando el robot en {host}...")
        result = check(host)
        for line in result.lines:
            print(f"  {line}")
        print()
        if result.ok:
            return remember(host)

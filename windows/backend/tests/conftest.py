"""Las pruebas no salen de esta PC: `robot.json` puede apuntar al brazo real."""

import ipaddress
import socket

import pytest


def _is_local(address) -> bool:
    if not isinstance(address, tuple):
        return True
    host = str(address[0])
    if host in {"", "localhost"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _guard(original):
    def connect(self, address):
        if not _is_local(address):
            # No es OSError: los reintentos de red del código no deben taparlo.
            pytest.fail(f"una prueba intentó conectarse a {address}", pytrace=True)
        return original(self, address)

    return connect


# Al importar, antes que cualquier prueba: `app.main` crea el robot al cargarse.
socket.socket.connect = _guard(socket.socket.connect)
socket.socket.connect_ex = _guard(socket.socket.connect_ex)

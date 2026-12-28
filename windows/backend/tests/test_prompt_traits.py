"""El prompt solo acepta ids conocidos."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pipeline.providers import PROMPT, build_prompt, resolve_style  # noqa: E402


def test_sin_rasgos_es_el_prompt_base():
    assert build_prompt(None) == PROMPT
    assert build_prompt([]) == PROMPT


def test_rasgo_conocido_se_agrega_y_el_desconocido_no():
    # Antes llevaba una corona, pero el chef ya ocupa la cabeza: dos sombreros
    # sobre el mismo cráneo es justo lo que ahora se descarta.
    prompt = build_prompt(["chef", "inventado", "lentes"])
    assert "plain toque" in prompt
    assert "round glasses" in prompt
    assert "inventado" not in prompt
    assert "NO hatching" in prompt


def test_oficio_y_accesorio_nuevos():
    prompt = build_prompt(["piloto", "lentes", "no-existe"])
    assert "peaked cap" in prompt
    assert "round glasses" in prompt
    assert "no-existe" not in prompt


def test_pide_los_dos_estilos_en_una_sola_imagen():
    assert "LEFT HALF: a faithful minimal portrait" in PROMPT
    assert "RIGHT HALF: minimal anime line art" in PROMPT
    assert "Do not draw a dividing line" in PROMPT
    assert "caricature" not in PROMPT and "cartoon" not in PROMPT


def test_los_rasgos_van_en_los_dos_dibujos():
    assert "to both drawings" in build_prompt(["chef"])


def test_un_estilo_que_ya_no_existe_cae_en_retrato():
    assert resolve_style("anime") == "anime"
    assert resolve_style("caricatura") == resolve_style(None) == "retrato"

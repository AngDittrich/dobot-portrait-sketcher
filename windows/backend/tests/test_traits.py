"""Accesorios nuevos y la flor que cambia de oreja.

El modelo tiene un sesgo fijo: con "behind one ear" siempre la dibujaba del
mismo lado, y en la cabina todos los retratos se veían calcados. El lado se
dice explícito y cambia por visita.
"""

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pipeline.providers import (  # noqa: E402
    TRAIT_LINES,
    TRAIT_SLOTS,
    build_prompt,
    filter_traits,
)


def test_flor_uses_the_ear_it_is_told():
    prompt = build_prompt(["flor"], ear_side="right")
    assert "behind the right ear" in prompt
    assert "behind the left ear" not in prompt


def test_flor_picks_a_side_on_its_own():
    sides = {build_prompt(["flor"]) for _ in range(40)}
    joined = " ".join(sides)
    assert "behind the right ear" in joined
    assert "behind the left ear" in joined


def test_flower_never_lands_over_glasses_or_face():
    prompt = build_prompt(["flor"], ear_side="left")
    assert "never over the glasses or the face" in prompt


def test_new_accessories_reach_the_prompt():
    for trait, word in (("aretes", "earring"), ("diadema", "headband")):
        assert trait in TRAIT_LINES
        assert word in build_prompt([trait])


def test_earrings_step_aside_for_headphones():
    # Los audífonos tapan la oreja: pedir ambos dibuja dos cosas encimadas.
    assert filter_traits(["musico", "aretes"]) == ["musico"]


def test_hats_step_aside_for_headphones():
    # La banda de los audífonos ya ocupa la cabeza.
    for hat in ("sombrero", "gorra", "corona", "diadema"):
        assert filter_traits(["musico", hat]) == ["musico"]


def test_every_pair_on_screen_has_its_example():
    # La pantalla pide el archivo por nombre: si falta uno, sale imagen rota.
    root = Path(__file__).parents[2] / "frontend" / "public" / "ejemplos"
    outfits = [t for t, slots in TRAIT_SLOTS.items() if "body" in slots]
    extras = [t for t in TRAIT_SLOTS if t not in outfits]
    names = ["base", *TRAIT_SLOTS]
    names += [f"{o}-{e}" for o in outfits for e in extras if len(filter_traits([o, e])) == 2]
    for style in ("retrato", "anime"):
        found = {path.stem for path in (root / style).glob("*.webp")}
        assert found == set(names)


def test_two_hair_pieces_do_not_stack():
    assert len(filter_traits(["flor", "diadema"])) == 1


def test_prompt_has_no_leftover_placeholder():
    prompt = build_prompt(["flor"], ear_side="right")
    assert not re.search(r"\{|\}", prompt)

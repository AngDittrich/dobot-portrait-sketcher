"""La cabina ya no arma el pedido a OpenRouter: eso lo hace PhotoBootServer."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.pipeline import providers  # noqa: E402


def test_la_cabina_no_llama_a_openrouter():
    source = open(providers.__file__, encoding="utf-8").read()
    assert "openrouter.ai" not in source
    assert "OPENROUTER_API_KEY" not in source
    assert "Authorization" not in source

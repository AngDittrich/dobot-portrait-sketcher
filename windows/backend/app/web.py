"""Sirve la pantalla ya compilada desde el mismo backend.

Así la PC de la cabina no necesita Node: basta `frontend/dist`, que sale de
`pnpm build`. Sin esa carpeta no se registra nada y se usa `pnpm dev`.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def serve_frontend(app: FastAPI, dist: Path = DIST) -> bool:
    """Registra la pantalla. Va al final: atiende lo que la API no atendió."""
    root = dist.resolve()
    index = root / "index.html"
    if not index.is_file():
        return False
    # En Windows el tipo sale del registro y a veces `.js` es texto plano: el
    # navegador rechaza el módulo y la pantalla queda en blanco.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("image/webp", ".webp")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="No existe")
        target = (root / path).resolve()
        if target.is_relative_to(root) and target.is_file():
            return FileResponse(target)
        # `/admin` y sus secciones son rutas de la aplicación, no archivos.
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return True

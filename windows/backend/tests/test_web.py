"""La pantalla compilada sale del backend sin tapar la API ni enseñar otros archivos."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.web import serve_frontend


def _cabina(tmp_path) -> TestClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<p>cabina</p>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("1", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRETO=1", encoding="utf-8")
    app = FastAPI()

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    assert serve_frontend(app, dist)
    return TestClient(app)


def test_pantalla_rutas_y_api(tmp_path) -> None:
    web = _cabina(tmp_path)
    assert "cabina" in web.get("/").text
    assert "cabina" in web.get("/admin/calibracion").text
    assert web.get("/assets/app.js").headers["content-type"].startswith("text/javascript")
    assert web.get("/api/health").json() == {"status": "ok"}
    assert web.get("/api/no-existe").status_code == 404


def test_no_sale_de_la_carpeta(tmp_path) -> None:
    web = _cabina(tmp_path)
    for path in ("/..%2f.env", "/%2e%2e/.env", "/assets/..%2f..%2f.env"):
        assert "SECRETO" not in web.get(path).text


def test_sin_compilar_no_registra_nada(tmp_path) -> None:
    app = FastAPI()
    before = len(app.routes)
    assert serve_frontend(app, tmp_path) is False
    assert len(app.routes) == before

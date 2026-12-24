"""El papel baja una hoja por retrato y el lápiz baja con él, sin pasarse de la pila."""

import asyncio
import re

import pytest

from app import main
from app.admin_ops import drop_tokens, issue_token
from app.robot import booth as booth_ops
from app.robot import stack as stack_ops
from app.robot.client import DrawCancelled, MG400Client, MockRobotClient, Segment
from app.robot.frame import Frame
from app.robot.mg400 import Reply
from app.robot.stack import Stack, StackError
from app.store import Sketch

ESQUINAS = {
    "tl": {"x": 390.0, "y": 74.0, "z": -60.0, "r": 0.0},
    "tr": {"x": 390.0, "y": -74.0, "z": -61.0, "r": 0.0},
    "bl": {"x": 285.0, "y": 74.0, "z": -60.5, "r": 0.0},
}


def _marco(baja: float = 0.0, solo: str | None = None) -> Frame:
    return Frame.from_dict(
        {k: {**p, "z": p["z"] - (baja if solo in (None, k) else 0.0)} for k, p in ESQUINAS.items()}
    )


class Enlace:
    def __init__(self) -> None:
        self.moves: list[str] = []

    def move(self, command: str) -> Reply:
        self.moves.append(command)
        return Reply(code=0, value="")

    def dashboard(self, _command: str) -> Reply:
        return Reply(code=0, value="")

    def prepare(self, _percent: int = 20) -> None:
        return None

    def alturas(self) -> list[float]:
        return [float(re.match(r"MovL\([^,]+,[^,]+,([^,]+)", m).group(1)) for m in self.moves]


def _robot(enlace: Enlace) -> MG400Client:
    return MG400Client(
        link=enlace, z_draw=0.0, z_travel=8.0, frame=_marco(), wait_arrival=False, pace_lead_s=0.0
    )


@pytest.fixture
def cabina(tmp_path, monkeypatch):
    monkeypatch.setattr(stack_ops, "PATH", tmp_path / "pila.json")
    monkeypatch.setattr(stack_ops, "SIM_PATH", tmp_path / "pila_simulada.json")
    monkeypatch.setattr(booth_ops, "PATH", tmp_path / "robot.json")
    enlace = Enlace()
    robot = _robot(enlace)
    monkeypatch.setattr(main, "robot", robot)
    drop_tokens()
    token = issue_token()
    main.sketches.put(
        "sk_pila",
        Sketch(
            id="sk_pila",
            preview="",
            svg="",
            strokes=[],
            segments=[{"type": "draw", "points": [[10.0, 10.0], [60.0, 10.0], [60.0, 60.0]]}],
            stats={"target_width_mm": 70.0, "height_mm": 70.0, "est_total_seconds": 1.0},
        ),
    )

    def pila(**body) -> dict:
        return asyncio.run(main.admin_stack(body, x_admin_token=token))["stack"]

    async def _dibujar() -> str:
        job = main.jobs.get((await main.create_job(main.JobRequest(sketch_id="sk_pila")))["job_id"])
        while job.finished_at is None or main.busy.active():
            await asyncio.sleep(0.001)
        return job.status

    def dibujar() -> list[float]:
        enlace.moves.clear()
        assert asyncio.run(_dibujar()) == "done"
        return enlace.alturas()

    cabina = type("Cabina", (), {})()
    cabina.pila, cabina.dibujar, cabina.robot, cabina.token, cabina.intentar = (
        pila, dibujar, robot, token, _dibujar,
    )
    return cabina


def test_cada_retrato_baja_una_hoja(cabina) -> None:
    sin_pila = cabina.dibujar()
    cabina.pila(action="start", sheets=100, height_mm=10.0)

    assert cabina.dibujar() == sin_pila
    segundo = cabina.dibujar()
    assert segundo == pytest.approx([z - 0.1 for z in sin_pila], abs=0.0011)
    for _ in range(8):
        ultimo = cabina.dibujar()
    assert ultimo == pytest.approx([z - 0.9 for z in sin_pila], abs=0.0011)
    # Sobrevive a un reinicio: la cuenta sale del disco.
    assert stack_ops.load(False).left == 90


def test_nunca_baja_mas_que_la_pila_y_se_detiene_sin_hojas(cabina) -> None:
    arriba = min(cabina.dibujar())
    cabina.pila(action="start", sheets=3, height_mm=0.3)
    for _ in range(3):
        alturas = cabina.dibujar()
        assert min(alturas) > arriba - 0.3
    with pytest.raises(main.HTTPException) as falla:
        asyncio.run(cabina.intentar())
    assert falla.value.status_code == 409 and "hojas" in falla.value.detail

    # Otra pila del mismo papel regresa la altura sin enseñar las esquinas.
    cabina.pila(action="refill", sheets=3)
    assert min(cabina.dibujar()) == pytest.approx(arriba, abs=0.0011)


def test_mas_hojas_que_al_calibrar_suben_el_lapiz_y_el_viaje(cabina) -> None:
    antes = cabina.dibujar()
    cabina.pila(action="start", sheets=100, height_mm=10.0)
    cabina.pila(action="refill", sheets=130)
    assert cabina.dibujar() == pytest.approx([z + 3.0 for z in antes], abs=0.0011)
    # La levantada al cancelar no pasa por el plano: también tiene que librar.
    assert cabina.robot.z_travel == pytest.approx(-60.0 + 8.0 + 3.0, abs=0.05)


def test_un_dibujo_cortado_gasta_hoja_solo_si_hubo_tinta(cabina, monkeypatch) -> None:
    cabina.pila(action="start", sheets=50, height_mm=5.0)

    def cortar(avance: float):
        async def draw(_trajectory, on_progress, **_kw) -> None:
            await on_progress(avance, Segment("draw"))
            raise DrawCancelled()

        return draw

    monkeypatch.setattr(cabina.robot, "draw", cortar(0.0))
    asyncio.run(cabina.intentar())
    assert stack_ops.load(False).left == 50
    monkeypatch.setattr(cabina.robot, "draw", cortar(0.3))
    asyncio.run(cabina.intentar())
    assert stack_ops.load(False).left == 49


def test_ir_a_una_esquina_guardada_baja_con_la_pila(cabina, monkeypatch) -> None:
    cabina.pila(action="start", sheets=100, height_mm=10.0)
    cabina.pila(action="adjust", delta=-20)
    visitas = []

    async def visit(_x, _y, z, *_a, **_k) -> None:
        visitas.append(z)

    monkeypatch.setattr(cabina.robot, "visit", visit)

    def ir(marco: Frame) -> float:
        cuerpo = {"corner": "tl", "corners": marco.as_dict()}
        asyncio.run(main.admin_goto(cuerpo, x_admin_token=cabina.token))
        return visitas[-1]

    guardada = _marco()
    assert ir(guardada) == pytest.approx(guardada.tl.z - 2.0)
    # Recién tomadas y sin guardar: ya están a la altura de hoy.
    nueva = _marco(baja=2.0)
    assert ir(nueva) == pytest.approx(nueva.tl.z)


def test_guardar_esquinas_nuevas_no_baja_dos_veces(cabina) -> None:
    cabina.pila(action="start", sheets=100, height_mm=10.0)
    cabina.pila(action="adjust", delta=-30)
    datos = main.booth_from_client(cabina.robot)

    main.admin_settings({**datos, "corners": _marco().as_dict()}, x_admin_token=cabina.token)
    assert stack_ops.load(False).drop_mm == pytest.approx(3.0)

    with pytest.raises(main.HTTPException) as falla:
        main.admin_settings(
            {**datos, "corners": _marco(baja=3.0, solo="tl").as_dict()}, x_admin_token=cabina.token
        )
    assert "las tres" in falla.value.detail
    assert cabina.robot.frame.tl.z == pytest.approx(_marco().tl.z)

    main.admin_settings({**datos, "corners": _marco(baja=3.0).as_dict()}, x_admin_token=cabina.token)
    guardada = stack_ops.load(False)
    assert (guardada.taught, guardada.left, guardada.drop_mm) == (70, 70, 0.0)


def test_medir_con_la_punta_corrige_el_grueso(cabina, monkeypatch) -> None:
    cabina.pila(action="start", sheets=100, height_mm=10.0)
    cabina.pila(action="adjust", delta=-40)
    x, y = 337.5, 0.0
    real = stack_ops.plane_z(_marco(), x, y) - 40 * 0.11

    async def aligned_pose() -> dict:
        return {"x": x, "y": y, "z": real, "r": 0.0, "j4": -50.0}

    monkeypatch.setattr(cabina.robot, "aligned_pose", aligned_pose)
    assert cabina.pila(action="measure")["sheet_mm"] == pytest.approx(0.11)


def test_la_altura_del_plano_coincide_con_el_marco() -> None:
    marco = _marco()
    for u, v in ((0, 0), (50, 30), (marco.width, marco.height)):
        x, y, z, _r = marco.to_robot(u, v)
        assert stack_ops.plane_z(marco, x, y) == pytest.approx(z, abs=0.01)
    with pytest.raises(StackError):
        stack_ops.plane_z(marco, 200.0, 0.0)


@pytest.mark.parametrize("hojas,alto", [(0, 5), (100, 100), (10, 9), (100, 1), ("x", 5), (50, None)])
def test_una_pila_imposible_se_rechaza(hojas, alto) -> None:
    with pytest.raises(StackError):
        stack_ops.start(hojas, alto)


def test_medir_con_pocas_hojas_o_un_archivo_roto_avisa(cabina) -> None:
    with pytest.raises(StackError):
        stack_ops.measure(Stack(100, 95, 0.1), _marco(), 337.5, 0.0, -61.0)
    stack_ops.PATH.write_text("{", encoding="utf-8")
    with pytest.raises(main.HTTPException):
        asyncio.run(cabina.intentar())
    assert "stack_error" in main._stack_status()


def test_el_simulador_no_toca_la_cuenta_real(cabina, monkeypatch) -> None:
    cabina.pila(action="start", sheets=100, height_mm=10.0)
    monkeypatch.setattr(main, "robot", MockRobotClient(time_scale=0.0))
    cabina.pila(action="start", sheets=20, height_mm=2.0)
    asyncio.run(cabina.intentar())
    assert stack_ops.load(True).left == 19
    assert stack_ops.load(False).left == 100

"""silkreel · 缫丝煮茧纤度封存与丝绞发运台。"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import (
    bath_stub,
    board_grade_flow,
    bobbin_flow,
    cocoon_flow,
    cohesion_flow,
    cook_flow,
    denier_seal_flow,
    denier_stub,
    identity,
    mutex,
    ply_plan_flow,
    policy,
    reports,
    ship_flow,
    skein_flow,
    silk_rules,
    store,
)

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"

app = FastAPI(title="silkreel", version="1.0.0")
_CONN = None


def db():
    global _CONN
    if _CONN is None:
        _CONN = store.bootstrap()
        identity.ensure_demo_staff(_CONN)
        denier_stub.ensure(_CONN)
        bath_stub.ensure(_CONN)
        _CONN.commit()
    return _CONN


@contextmanager
def request_conn():
    """silkreel-08 判级/并丝链路使用每请求独立 SQLite 连接。

    全应用原有写口共用 db() 单连接（check_same_thread=False），在并发双请求下
    两个线程会共享同一连接的事务状态：一方的 commit 可能提前提交另一方未完成
    的事务。f08 链路（黑板判级 → 影子并丝 → 「判级并丝锁」原子升正）对并发
    边界要求可断言，故每个请求开独立连接指向同一库文件，事务与锁裁决按真实
    多连接争用进行；请求结束即关闭（异常时 close 自动回滚未提交事务）。
    """
    conn = store.open_db()
    try:
        yield conn
    finally:
        conn.close()


@app.on_event("startup")
def _startup():
    db()


def actor_from(authorization: str | None, *, write: bool = False) -> dict:
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    try:
        return identity.require(token, write=write)
    except PermissionError as e:
        raise HTTPException(status_code=401, detail=str(e)) from e


def map_err(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, policy.PolicyError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, HTTPException):
        return exc
    return HTTPException(status_code=500, detail=str(exc))


class LoginBody(BaseModel):
    login_name: str
    password: str


@app.post("/api/login")
def api_login(body: LoginBody):
    try:
        return identity.login(db(), body.login_name, body.password)
    except PermissionError as e:
        raise HTTPException(status_code=401, detail=str(e)) from e


@app.get("/api/me")
def api_me(authorization: str | None = Header(default=None)):
    return actor_from(authorization)


@app.get("/api/meta")
def api_meta():
    return {
        "product": "silkreel",
        "domain": "其它垂类",
        "sub": "缫丝·煮茧纤度封存与丝绞发运",
        "blurb": policy.DOMAIN_BLURB,
        "handbook": policy.handbook_blocks(),
        "denier_targets": silk_rules.DENIER_TARGETS,
        "process_steps": silk_rules.process_steps(),
        "sort_hints": silk_rules.batch_sort_hints(),
        "board_shifts": list(silk_rules.BOARD_SHIFTS),
        "board_grades": list(silk_rules.BOARD_GRADES),
        "board_ply_lock": mutex.BOARD_PLY_LOCK_NAME,
    }


class DenierExplainBody(BaseModel):
    avg_denier: float
    cv_pct: float


@app.post("/api/denier/explain")
def api_denier_explain(body: DenierExplainBody, authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return {
        "grade": silk_rules.grade_from_denier(body.avg_denier, body.cv_pct),
        "text": silk_rules.explain_grade(body.avg_denier, body.cv_pct),
    }


@app.get("/api/dashboard")
def api_dashboard(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return reports.dashboard(db())


@app.get("/api/journal")
def api_journal(
    authorization: str | None = Header(default=None),
    limit: int = Query(60, ge=1, le=200),
):
    actor_from(authorization)
    return store.fetchall(
        db(),
        "SELECT * FROM event_journal ORDER BY id DESC LIMIT ?",
        (limit,),
    )


@app.get("/api/mutex")
def api_mutex(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return mutex.list_state(db())


# ---------- cocoon ----------
class BatchBody(BaseModel):
    batch_code: str
    origin_hall: str
    gross_kg: float
    net_kg: float
    note: str = ""


class SortLineBody(BaseModel):
    line_no: int
    cage_count: int
    upper_grade: str
    defect_pct: float = 0
    weighed_kg: float


@app.get("/api/batches")
def api_batches(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return cocoon_flow.list_batches(db())


@app.post("/api/batches")
def api_create_batch(body: BatchBody, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        return cocoon_flow.create_batch(
            db(),
            batch_code=body.batch_code,
            origin_hall=body.origin_hall,
            gross_kg=body.gross_kg,
            net_kg=body.net_kg,
            note=body.note,
            actor=user["login_name"],
        )
    except Exception as e:
        raise map_err(e) from e


@app.get("/api/batches/{batch_id}")
def api_batch(batch_id: int, authorization: str | None = Header(default=None)):
    actor_from(authorization)
    row = cocoon_flow.get_batch(db(), batch_id)
    if not row:
        raise HTTPException(status_code=404, detail="茧批不存在")
    row = dict(row)
    row["sort_lines"] = cocoon_flow.sort_lines(db(), batch_id)
    return row


@app.post("/api/batches/{batch_id}/sort-lines")
def api_add_sort_line(
    batch_id: int, body: SortLineBody, authorization: str | None = Header(default=None)
):
    user = actor_from(authorization, write=True)
    try:
        return cocoon_flow.add_sort_line(
            db(),
            batch_id,
            line_no=body.line_no,
            cage_count=body.cage_count,
            upper_grade=body.upper_grade,
            defect_pct=body.defect_pct,
            weighed_kg=body.weighed_kg,
            actor=user["login_name"],
        )
    except Exception as e:
        raise map_err(e) from e


@app.post("/api/batches/{batch_id}/lock")
def api_lock_batch(batch_id: int, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        return cocoon_flow.lock_batch(db(), batch_id, user["login_name"])
    except Exception as e:
        raise map_err(e) from e


# ---------- cook ----------
class CookSessionBody(BaseModel):
    session_code: str
    batch_id: int
    bath_lane: str
    target_cycles: int = 3
    note: str = ""


@app.get("/api/cook-sessions")
def api_cook_sessions(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return cook_flow.list_sessions(db())


@app.get("/api/cook-sessions/{session_id}")
def api_cook_session(session_id: int, authorization: str | None = Header(default=None)):
    actor_from(authorization)
    row = cook_flow.get_session(db(), session_id)
    if not row:
        raise HTTPException(status_code=404, detail="场次不存在")
    row = dict(row)
    row["cycles"] = cook_flow.session_cycles(db(), session_id)
    return row


@app.post("/api/cook-sessions")
def api_open_cook(body: CookSessionBody, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        return cook_flow.open_session(
            db(),
            session_code=body.session_code,
            batch_id=body.batch_id,
            bath_lane=body.bath_lane,
            target_cycles=body.target_cycles,
            note=body.note,
            actor=user["login_name"],
        )
    except Exception as e:
        raise map_err(e) from e


@app.post("/api/cook-sessions/{session_id}/close")
def api_close_cook(session_id: int, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        return cook_flow.close_session(db(), session_id, user["login_name"])
    except Exception as e:
        raise map_err(e) from e


# ---------- denier ----------
class CurveBody(BaseModel):
    curve_code: str
    session_id: int
    spindle_lane: str
    as_shadow: bool = False


class PointBody(BaseModel):
    denier: float
    tension_cn: float
    use_stub: bool = False


@app.get("/api/curves")
def api_curves(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return denier_seal_flow.list_curves(db())


@app.post("/api/curves")
def api_open_curve(body: CurveBody, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        return denier_seal_flow.open_curve(
            db(),
            curve_code=body.curve_code,
            session_id=body.session_id,
            spindle_lane=body.spindle_lane,
            as_shadow=body.as_shadow,
            actor=user["login_name"],
        )
    except Exception as e:
        raise map_err(e) from e


@app.get("/api/curves/{curve_id}")
def api_curve(curve_id: int, authorization: str | None = Header(default=None)):
    actor_from(authorization)
    row = denier_seal_flow.get_curve(db(), curve_id)
    if not row:
        raise HTTPException(status_code=404, detail="曲线不存在")
    row = dict(row)
    row["points"] = denier_seal_flow.curve_points(db(), curve_id)
    return row


@app.post("/api/curves/{curve_id}/points")
def api_curve_point(
    curve_id: int, body: PointBody, authorization: str | None = Header(default=None)
):
    user = actor_from(authorization, write=True)
    try:
        return denier_seal_flow.add_point(
            db(),
            curve_id,
            denier=body.denier,
            tension_cn=body.tension_cn,
            use_stub=body.use_stub,
            actor=user["login_name"],
        )
    except Exception as e:
        raise map_err(e) from e


@app.post("/api/curves/{curve_id}/seal")
def api_seal_curve(curve_id: int, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        return denier_seal_flow.seal_curve(db(), curve_id, user["login_name"])
    except Exception as e:
        raise map_err(e) from e


# ---------- bobbin ----------
class SpoolBody(BaseModel):
    spool_code: str
    session_id: int
    curve_id: int | None = None
    gross_g: float
    tare_g: float
    length_m: float


@app.get("/api/spools")
def api_spools(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return bobbin_flow.list_spools(db())


@app.post("/api/spools")
def api_wind_spool(body: SpoolBody, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        return bobbin_flow.wind_spool(
            db(),
            spool_code=body.spool_code,
            session_id=body.session_id,
            curve_id=body.curve_id,
            gross_g=body.gross_g,
            tare_g=body.tare_g,
            length_m=body.length_m,
            actor=user["login_name"],
        )
    except Exception as e:
        raise map_err(e) from e


# ---------- cohesion ----------
class CohesionBody(BaseModel):
    check_code: str
    spool_id: int
    curve_id: int
    cohesion_n: float
    cut_mm: float
    as_shadow: bool = False


@app.get("/api/cohesion-checks")
def api_cohesion_checks(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return cohesion_flow.list_checks(db())


@app.post("/api/cohesion-checks")
def api_cohesion_check(body: CohesionBody, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        return cohesion_flow.record_check(
            db(),
            check_code=body.check_code,
            spool_id=body.spool_id,
            curve_id=body.curve_id,
            cohesion_n=body.cohesion_n,
            cut_mm=body.cut_mm,
            as_shadow=body.as_shadow,
            actor=user["login_name"],
        )
    except Exception as e:
        raise map_err(e) from e


# ---------- skein ----------
class SkeinBody(BaseModel):
    lot_code: str
    check_id: int
    gross_kg: float
    net_kg: float
    remaining_m: float
    warehouse_slot: str


@app.get("/api/skein-lots")
def api_skein_lots(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return skein_flow.list_lots(db())


@app.post("/api/skein-lots")
def api_store_skein(body: SkeinBody, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        return skein_flow.store_skein(
            db(),
            lot_code=body.lot_code,
            check_id=body.check_id,
            gross_kg=body.gross_kg,
            net_kg=body.net_kg,
            remaining_m=body.remaining_m,
            warehouse_slot=body.warehouse_slot,
            actor=user["login_name"],
        )
    except Exception as e:
        raise map_err(e) from e


# ---------- ship ----------
class ShipBody(BaseModel):
    manifest_code: str
    lot_id: int
    ship_kg: float
    consignee: str


@app.get("/api/ship-manifests")
def api_ship_manifests(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return ship_flow.list_manifests(db())


@app.post("/api/ship-manifests")
def api_ship(body: ShipBody, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        return ship_flow.create_ship(
            db(),
            manifest_code=body.manifest_code,
            lot_id=body.lot_id,
            ship_kg=body.ship_kg,
            consignee=body.consignee,
            actor=user["login_name"],
        )
    except Exception as e:
        raise map_err(e) from e


# ---------- sr_f08 · 黑板条干判级 → 并丝计划（择乙：影子暂存 + 原子升正） ----------
class BoardGradeBody(BaseModel):
    board_code: str
    shift: str = "辛班"
    lane: str = ""
    evenness_cv: float = 0.0
    thin_places: int = 0
    thick_places: int = 0
    neps: int = 0
    board_blocks: int = 10
    note: str = ""


class BoardVerdictBody(BaseModel):
    grade: str


class PlyShadowBody(BaseModel):
    board_id: int
    ply_spec: str = "2合1"
    scheduled_slot: str = ""
    shadow_code: str | None = None
    note: str = ""


class PlyPromoteBody(BaseModel):
    plan_code: str | None = None


@app.get("/api/board-grades")
def api_board_grades(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    with request_conn() as conn:
        return board_grade_flow.list_boards(conn)


@app.post("/api/board-grades")
def api_record_board(body: BoardGradeBody, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        with request_conn() as conn:
            return board_grade_flow.record_board(
                conn,
                board_code=body.board_code,
                shift=body.shift,
                lane=body.lane,
                evenness_cv=body.evenness_cv,
                thin_places=body.thin_places,
                thick_places=body.thick_places,
                neps=body.neps,
                board_blocks=body.board_blocks,
                note=body.note,
                actor=user["login_name"],
            )
    except Exception as e:
        raise map_err(e) from e


@app.get("/api/board-grades/{board_id}")
def api_board_grade(board_id: int, authorization: str | None = Header(default=None)):
    actor_from(authorization)
    with request_conn() as conn:
        row = board_grade_flow.get_board(conn, board_id)
    if not row:
        raise HTTPException(status_code=404, detail="黑板条干记录不存在")
    return row


@app.post("/api/board-grades/{board_id}/grade")
def api_grade_board(
    board_id: int, body: BoardVerdictBody, authorization: str | None = Header(default=None)
):
    user = actor_from(authorization, write=True)
    try:
        with request_conn() as conn:
            return board_grade_flow.grade_board(conn, board_id, body.grade, user["login_name"])
    except Exception as e:
        raise map_err(e) from e


@app.get("/api/ply-shadows")
def api_ply_shadows(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    with request_conn() as conn:
        return ply_plan_flow.list_shadows(conn)


@app.post("/api/ply-shadows")
def api_stage_ply_shadow(body: PlyShadowBody, authorization: str | None = Header(default=None)):
    user = actor_from(authorization, write=True)
    try:
        with request_conn() as conn:
            return ply_plan_flow.stage_shadow(
                conn,
                board_id=body.board_id,
                ply_spec=body.ply_spec,
                scheduled_slot=body.scheduled_slot,
                actor=user["login_name"],
                shadow_code=body.shadow_code,
                note=body.note,
            )
    except Exception as e:
        raise map_err(e) from e


@app.post("/api/ply-shadows/{shadow_id}/promote")
def api_ply_promote(
    shadow_id: int, body: PlyPromoteBody, authorization: str | None = Header(default=None)
):
    user = actor_from(authorization, write=True)
    try:
        with request_conn() as conn:
            return ply_plan_flow.promote_shadow(
                conn,
                shadow_id=shadow_id,
                actor=user["login_name"],
                plan_code=body.plan_code,
            )
    except Exception as e:
        raise map_err(e) from e


@app.get("/api/ply-plans")
def api_ply_plans(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    with request_conn() as conn:
        return ply_plan_flow.list_formal(conn)


@app.get("/api/ply/board")
def api_ply_board(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    with request_conn() as conn:
        return ply_plan_flow.ply_board(conn)


# ---------- stubs ----------
class StubPatch(BaseModel):
    linked: bool | None = None
    last_denier: float | None = None
    last_temp_c: float | None = None


@app.get("/api/stubs/denier")
def api_stub_denier(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return denier_stub.read(db())


@app.patch("/api/stubs/denier")
def api_patch_denier(body: StubPatch, authorization: str | None = Header(default=None)):
    actor_from(authorization, write=True)
    return denier_stub.patch(
        db(), linked=body.linked, last_denier=body.last_denier
    )


@app.get("/api/stubs/bath")
def api_stub_bath(authorization: str | None = Header(default=None)):
    actor_from(authorization)
    return bath_stub.read(db())


@app.patch("/api/stubs/bath")
def api_patch_bath(body: StubPatch, authorization: str | None = Header(default=None)):
    actor_from(authorization, write=True)
    return bath_stub.patch(db(), linked=body.linked, last_temp_c=body.last_temp_c)


@app.get("/api/health")
def api_health():
    return {"ok": True, "product": "silkreel"}


@app.get("/")
def index():
    return FileResponse(FRONTEND / "login.html")


@app.get("/{page_name}.html")
def html_page(page_name: str):
    path = FRONTEND / f"{page_name}.html"
    if path.is_file():
        return FileResponse(path)
    raise HTTPException(status_code=404, detail="页面不存在")


app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")
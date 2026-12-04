"""sr_f08 · 甲分栏：黑板判级齐套闸 × 正式并丝计划的落库边界。

事故：辛班 HB-辛-08 黑板条干未判级（判级章未落）却入并丝计划 PL-辛-08。

路径抉择（本仓只走乙，不两路并用）：
  乙 = 影子并丝匣暂存 → 正式并丝栏升正前零改 → 判级齐套后确认原子升正。
乙的“升正”事务内部落实甲路径的硬边界：判级齐套闸与正式并丝写入同事务，
闸失败则事务回滚、正式栏零增。因此本文件经唯一正式写入口（影子升正）断言
甲口径的**落库边界**；页面是否刷成假绿归 sr_f08_mirage_ply.py 分栏，锁争用
归 sr_f08_race_board.py，两边口径不得混用。

红灯要求：本文件在实现缺失时必须先红（端点 404 / 表不存在 / 断言失败）。
"""
from __future__ import annotations

import json

from sr_f08_support import (
    INCIDENT_BOARD_CODE,
    INCIDENT_PHRASE,
    INCIDENT_PLAN_CODE,
    LOCK_NAME,
    journal_blob,
    load_fixture,
    plant_incident,
)


def _db():
    import app as app_mod

    return app_mod.db()


def test_fixture_named_ungraded_into_ply_and_lock():
    """夹具「未判级却入并丝计划」要素齐全，锁名精确为「判级并丝锁」。"""
    fx = load_fixture()
    assert fx["code"] == "silkreel-08"
    assert fx["scenario"] == INCIDENT_PHRASE
    assert fx["shift"] == "辛班"
    assert fx["lock_name"] == LOCK_NAME
    assert fx["board"]["board_code"] == INCIDENT_BOARD_CODE
    assert fx["board"]["graded"] == 0
    assert fx["board"]["grade"] == ""
    assert fx["illegal_formal_plan"]["plan_code"] == INCIDENT_PLAN_CODE
    assert fx["illegal_formal_plan"]["grade_token"] == ""


def test_incident_fixture_reproduces_accident_as_violation(client, auth):
    """先用夹具复现事故：事故行在正式栏可被认出是违规，而不是被洗白成合法。"""
    conn = _db()
    info = plant_incident(conn)
    assert info["board_id"] > 0 and info["illegal_plan_id"] > 0

    r = client.get("/api/ply/board", headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()

    board = next(b for b in data["board_view"] if b["board_code"] == INCIDENT_BOARD_CODE)
    assert board["graded"] in (0, False)
    assert board["can_formal_ply"] is False
    assert board["eligible"] is False
    assert board["tone"] == "block"

    illegal = next(p for p in data["formal"] if p["plan_code"] == INCIDENT_PLAN_CODE)
    assert illegal["violation"] is True
    assert illegal["gate_ok"] is False


def test_ungraded_promote_fails_and_formal_column_zero_increase(client, auth):
    """甲核心断言：未判级走升正闸失败，正式并丝栏零增（失败则正式栏零增）。"""
    conn = _db()
    info = plant_incident(conn)

    before = conn.execute("SELECT COUNT(*) AS c FROM ply_plans").fetchone()["c"]
    assert before == 1  # 仅夹具种下的那条事故行

    # 乙入口：未判级的并丝意图只许进影子并丝匣待排。
    stage = client.post(
        "/api/ply-shadows",
        headers=auth,
        json={
            "board_id": info["board_id"],
            "ply_spec": "2合1",
            "scheduled_slot": "辛班-并丝台1",
            "note": "辛班未判级先排影子",
        },
    )
    assert stage.status_code == 200, stage.text
    shadow = stage.json()
    assert shadow["status"] == "影子待排"
    assert int(shadow["board_graded"]) == 0
    shadow_id = shadow["id"]

    # 确认升正：齐套闸必须拒写，错误信息点明未判级/判级章。
    promote = client.post(
        f"/api/ply-shadows/{shadow_id}/promote",
        headers=auth,
        json={},
    )
    assert promote.status_code == 400, promote.text
    detail = promote.json()["detail"]
    assert "未判级" in detail
    assert "判级章" in detail

    # 落库边界可断言：正式栏行数不变，且没有任何新计划行。
    after = conn.execute("SELECT COUNT(*) AS c FROM ply_plans").fetchone()["c"]
    assert after == before == 1
    codes = [
        row["plan_code"]
        for row in conn.execute("SELECT plan_code FROM ply_plans ORDER BY id").fetchall()
    ]
    assert codes == [INCIDENT_PLAN_CODE]

    # 影子项原样停在待排，formal_plan_id 为空——升正前零改正式关联。
    shadows = client.get("/api/ply-shadows", headers=auth).json()
    mine = next(s for s in shadows if s["id"] == shadow_id)
    assert mine["status"] == "影子待排"
    assert mine["formal_plan_id"] is None
    assert mine["promoted_at"] in ("", None)


def test_graded_stamp_then_atomic_promote_grows_formal_once(client, auth):
    """判级章落（齐套）后，影子项原子升正，正式栏恰好增一，重复升正被拒。"""
    conn = _db()
    info = plant_incident(conn)

    grade = client.post(
        f"/api/board-grades/{info['board_id']}/grade",
        headers=auth,
        json={"grade": "一"},
    )
    assert grade.status_code == 200, grade.text
    board = grade.json()
    assert int(board["graded"]) == 1
    assert board["grade"] == "一"
    assert board["grade_token"]
    stamp = board["grade_token"]

    stage = client.post(
        "/api/ply-shadows",
        headers=auth,
        json={"board_id": info["board_id"], "ply_spec": "2合1", "scheduled_slot": "辛班-并丝台1"},
    )
    assert stage.status_code == 200, stage.text
    shadow_id = stage.json()["id"]

    promote = client.post(
        f"/api/ply-shadows/{shadow_id}/promote",
        headers=auth,
        json={"plan_code": "PL-辛-08-升正"},
    )
    assert promote.status_code == 200, promote.text
    formal = promote.json()
    assert formal["plan_code"] == "PL-辛-08-升正"
    assert formal["grade_snapshot"] == "一"
    assert formal["grade_token"] == stamp
    assert formal["board_id"] == info["board_id"]

    count = conn.execute("SELECT COUNT(*) AS c FROM ply_plans").fetchone()["c"]
    assert count == 2  # 事故行 + 唯一原子升正行

    shadows = client.get("/api/ply-shadows", headers=auth).json()
    mine = next(s for s in shadows if s["id"] == shadow_id)
    assert mine["status"] == "已升正"
    assert mine["formal_plan_id"] == formal["id"]

    # 同一影子项不得二次升正（防双成/重复正式行）。
    again = client.post(
        f"/api/ply-shadows/{shadow_id}/promote",
        headers=auth,
        json={},
    )
    assert again.status_code in (400, 409), again.text
    assert conn.execute("SELECT COUNT(*) AS c FROM ply_plans").fetchone()["c"] == 2


def test_overview_must_not_lend_green_light_to_xin_ungraded(client, auth):
    """辛班禁借总览绿灯代排：总览并丝段对未判级事故给出阻断而非全绿。"""
    plant_incident(_db())
    dash = client.get("/api/dashboard", headers=auth)
    assert dash.status_code == 200, dash.text
    ply = dash.json()["ply"]
    assert ply["lock_name"] == LOCK_NAME
    assert ply["counts"]["ungraded"] >= 1
    assert ply["all_clear"] is False

    xin_blocked = [
        b
        for b in ply["board_view"]
        if b.get("shift") == "辛班" and not int(b.get("graded") or 0)
    ]
    assert xin_blocked, "总览必须列出辛班未判级黑板"
    for b in xin_blocked:
        assert b["can_formal_ply"] is False
        assert b["tone"] == "block"


def test_journal_separately_copies_incident_phrase_and_lock(client, auth):
    """日志另抄：event_journal 中可检索到事故原句与锁名「判级并丝锁」。"""
    conn = _db()
    info = plant_incident(conn)
    client.post(
        f"/api/board-grades/{info['board_id']}/grade",
        headers=auth,
        json={"grade": "二"},
    ).raise_for_status()
    shadow = client.post(
        "/api/ply-shadows",
        headers=auth,
        json={"board_id": info["board_id"], "ply_spec": "3合1"},
    ).json()
    client.post(
        f"/api/ply-shadows/{shadow['id']}/promote",
        headers=auth,
        json={},
    ).raise_for_status()

    blob = journal_blob(client, auth)
    assert INCIDENT_PHRASE in blob
    assert LOCK_NAME in blob
    # 事故流水 verb 可按编号检索
    rows = conn.execute(
        "SELECT verb, payload FROM event_journal WHERE verb='sr_f08.incident'"
    ).fetchall()
    assert rows, "必须有 sr_f08.incident 事故流水"
    payload = json.loads(rows[0]["payload"])
    assert payload["phrase"] == INCIDENT_PHRASE
    assert payload["lock_name"] == LOCK_NAME


def test_viewer_readonly_account_is_still_denied_write(client):
    """写权限账号口径不变：viewer 只读，黑板判级/并丝写口一律拒绝且零落库。

    既有 actor_from 把“只读角色禁止写”映射为 401（detail 明示只读）；
    按 REST 语义也可能是 403。这里断言拒绝本身 + 写后库中无任何新增。
    """
    login = client.post(
        "/api/login", json={"login_name": "viewer", "password": "silk-demo"}
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}

    r1 = client.post(
        "/api/board-grades",
        headers=headers,
        json={"board_code": "HB-拒", "shift": "辛班"},
    )
    assert r1.status_code in (401, 403), r1.text
    assert "只读" in r1.json()["detail"] or r1.status_code == 403
    r2 = client.post(
        "/api/ply-shadows",
        headers=headers,
        json={"board_id": 1, "ply_spec": "2合1"},
    )
    assert r2.status_code in (401, 403), r2.text
    r3 = client.post(
        "/api/board-grades/1/grade",
        headers=headers,
        json={"grade": "一"},
    )
    assert r3.status_code in (401, 403), r3.text

    # 落库边界：只读账号的三次写全部没有留下任何行。
    reeler = client.post(
        "/api/login", json={"login_name": "reeler", "password": "silk-demo"}
    ).json()["token"]
    rh = {"Authorization": f"Bearer {reeler}"}
    boards = client.get("/api/board-grades", headers=rh).json()
    assert all(b["board_code"] != "HB-拒" for b in boards)
    shadows = client.get("/api/ply-shadows", headers=rh).json()
    assert shadows == []
    plans = client.get("/api/ply-plans", headers=rh).json()
    assert plans == []


def test_meta_and_handbook_carry_chain_phrase_and_lock(client):
    """元数据/手册也抄录主链路与锁名，供页面与外部校验一致口径。"""
    meta = client.get("/api/meta")
    assert meta.status_code == 200, meta.text
    data = meta.json()
    assert data["board_ply_lock"] == LOCK_NAME
    assert "辛班" in data["board_shifts"]
    assert "一" in data["board_grades"]
    steps = [s["key"] for s in data["process_steps"]]
    assert steps[-2:] == ["board", "ply"]
    handbook_blob = json.dumps(data["handbook"], ensure_ascii=False)
    assert INCIDENT_PHRASE in handbook_blob
    assert LOCK_NAME in handbook_blob

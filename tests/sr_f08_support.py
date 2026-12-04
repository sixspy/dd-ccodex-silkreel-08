"""silkreel-08 共享测试支撑。

夹具「未判级却入并丝计划」（fixtures/sr_f08_board_ply.json）种入的是
修复前的事故边界：辛班黑板 HB-辛-08 条干已看样但判级章未落，旧直写口却
把 PL-辛-08 写进了正式并丝栏。三个 sr_f08 测试分栏共用本支撑，但各自只
断言自己那一栏的正确性口径：

- sr_f08_board_ply.py  —— 甲口径：正式并丝栏落库边界（失败零增 / 原子升正）
- sr_f08_mirage_ply.py —— 乙口径：并丝页/读模型不得把未判级刷成可入假绿
- sr_f08_race_board.py —— 争用口径：「判级并丝锁」并发双成必须被拦住
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

FIXTURE_PATH = ROOT / "fixtures" / "sr_f08_board_ply.json"

LOCK_NAME = "判级并丝锁"
INCIDENT_PHRASE = "未判级却入并丝计划"
INCIDENT_BOARD_CODE = "HB-辛-08"
INCIDENT_PLAN_CODE = "PL-辛-08"
XIN_SHIFT = "辛班"


def load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def plant_incident(conn, fx: dict | None = None, *, actor: str = "辛班当班") -> dict:
    """把夹具事故状态原样种入指定库（仅测试/脚本使用，不碰数据文件）。

    直接按修复前的旧直写边界落两行：未判级黑板 + 无判级章凭证的正式并丝行，
    并写一条含事故原句与锁名的流水。返回两个主键。
    """
    fx = fx or load_fixture()
    b = fx["board"]
    p = fx["illegal_formal_plan"]
    now = "2026-12-04T01:00:00+00:00"

    cur = conn.execute(
        """
        INSERT INTO board_grades(
            board_code, shift, lane, evenness_cv, thin_places, thick_places, neps,
            board_blocks, grade, graded, grade_token, graded_at, grader, note, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            b["board_code"],
            b.get("shift", XIN_SHIFT),
            b.get("lane", ""),
            float(b.get("evenness_cv", 0.0)),
            int(b.get("thin_places", 0)),
            int(b.get("thick_places", 0)),
            int(b.get("neps", 0)),
            int(b.get("board_blocks", 10)),
            b.get("grade", ""),
            int(b.get("graded", 0)),
            b.get("grade_token", ""),
            b.get("graded_at", ""),
            b.get("grader", ""),
            b.get("note", ""),
            now,
        ),
    )
    board_id = cur.lastrowid

    cur2 = conn.execute(
        """
        INSERT INTO ply_plans(
            plan_code, board_id, board_code, shift, ply_spec, scheduled_slot,
            grade_snapshot, grade_token, source_shadow_id, status, operator,
            created_at, promoted_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            p["plan_code"],
            board_id,
            p["board_code"],
            p.get("shift", XIN_SHIFT),
            p.get("ply_spec", "2合1"),
            p.get("scheduled_slot", ""),
            p.get("grade_snapshot", ""),
            p.get("grade_token", ""),
            None,
            p.get("status", "事故误入"),
            p.get("operator", actor),
            now,
            now,
        ),
    )
    plan_id = cur2.lastrowid

    conn.execute(
        """
        INSERT INTO event_journal(actor, verb, subject, payload, created_at)
        VALUES (?,?,?,?,?)
        """,
        (
            actor,
            "sr_f08.incident",
            f"board:{board_id}",
            json.dumps(
                {
                    "code": fx.get("code", "silkreel-08"),
                    "scenario": fx["scenario"],
                    "phrase": INCIDENT_PHRASE,
                    "lock_name": LOCK_NAME,
                    "shift": XIN_SHIFT,
                    "board_code": b["board_code"],
                    "plan_code": p["plan_code"],
                    "note": "夹具复现：辛班黑板条干未判级却入并丝计划",
                },
                ensure_ascii=False,
            ),
            now,
        ),
    )
    conn.commit()
    return {"board_id": board_id, "illegal_plan_id": plan_id}


def journal_blob(client, auth) -> str:
    r = client.get("/api/journal?limit=200", headers=auth)
    assert r.status_code == 200, r.text
    return json.dumps(r.json(), ensure_ascii=False)

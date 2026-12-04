"""silkreel-08 · 并丝计划服务（择乙路径，唯一正式写入口）。

路径抉择：本仓只走乙，不与甲的“请求即直写正式栏”两路并用。
  1. 未判级/已判级的并丝意图先入 ``ply_shadow_box``（影子并丝匣），
     未判级一律 ``影子待排``，对正式并丝栏 ``ply_plans`` 零改；
  2. 确认升正时，在「判级并丝锁」(mutex.BOARD_PLY_LOCK_NAME) 临界区内
     重读黑板并执行**判级齐套闸**（graded + grade + grade_token 齐备）；
  3. 齐套闸通过后，正式栏插入、影子行升正回写、流水在**同一事务**提交，
     任一失败回滚 → 正式栏零增（落实甲路径“失败则正式栏零增”的可断言边界）。

夹具种下的旧直写事故行（grade_snapshot/grade_token 为空）在读模型中被
标注 ``violation=True``，页面据此显示事故红标，绝不刷成可入假绿。
"""
from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime, timezone

from backend import board_grade_flow, mutex, store
from backend.policy import PolicyError, assert_board_grading_complete

LOCK_NAME = mutex.BOARD_PLY_LOCK_NAME

GUARD_TEXT = (
    "黑板条干未判级（判级章未落）禁入正式并丝计划；未判级并丝只许影子待排；"
    "升正须经「判级并丝锁」，齐套闸与正式栏写入同事务，失败正式栏零增。"
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------- 正式并丝栏 ----------

def list_formal(conn) -> list[dict]:
    return store.fetchall(
        conn,
        """
        SELECT p.*, b.shift AS board_shift, b.grade AS board_grade
        FROM ply_plans p
        LEFT JOIN board_grades b ON b.id = p.board_id
        ORDER BY p.id DESC
        """,
    )


def get_plan(conn, plan_id: int) -> dict | None:
    return store.fetchone(conn, "SELECT * FROM ply_plans WHERE id=?", (plan_id,))


# ---------- 影子并丝匣 ----------

def list_shadows(conn) -> list[dict]:
    return store.fetchall(
        conn,
        """
        SELECT s.*, b.grade AS board_grade, b.graded AS board_graded_flag,
               b.grade_token AS board_grade_token
        FROM ply_shadow_box s
        JOIN board_grades b ON b.id = s.board_id
        ORDER BY s.id DESC
        """,
    )


def get_shadow(conn, shadow_id: int) -> dict | None:
    return store.fetchone(conn, "SELECT * FROM ply_shadow_box WHERE id=?", (shadow_id,))


def _active_shadow_for_board(conn, board_id: int) -> dict | None:
    return store.fetchone(
        conn,
        "SELECT * FROM ply_shadow_box WHERE board_id=? AND status='影子待排' ORDER BY id DESC LIMIT 1",
        (board_id,),
    )


def stage_shadow(
    conn,
    *,
    board_id: int,
    ply_spec: str,
    scheduled_slot: str,
    actor: str,
    shadow_code: str | None = None,
    note: str = "",
) -> dict:
    """把并丝意图暂存进影子并丝匣。未判级也允许（且只允许）在此待排。"""
    board = board_grade_flow.get_board(conn, board_id)
    if not board:
        raise LookupError("黑板条干记录不存在")
    if not (ply_spec or "").strip():
        raise PolicyError("并丝规格不能为空（如 2合1）")
    active = _active_shadow_for_board(conn, board_id)
    if active:
        raise PolicyError(
            f"黑板 {board['board_code']} 已有影子待排项 {active['shadow_code']}，禁止重复暂存"
        )

    graded = board_grade_flow.is_graded(board)
    code = (shadow_code or "").strip() or f"YS-{board['board_code']}-{secrets.token_hex(3)}"
    reason = "已判级·待确认升正" if graded else "未判级·只许影子待排"
    now = _now()
    try:
        cur = conn.execute(
            """
            INSERT INTO ply_shadow_box(
                shadow_code, board_id, board_code, shift, ply_spec, scheduled_slot,
                board_graded, reason, status, note, formal_plan_id, operator,
                created_at, promoted_at)
            VALUES (?,?,?,?,?,?,?,?, '影子待排', ?, NULL, ?, ?, '')
            """,
            (
                code,
                board_id,
                board["board_code"],
                board.get("shift", ""),
                (ply_spec or "2合1").strip(),
                (scheduled_slot or "").strip(),
                1 if graded else 0,
                reason,
                (note or "").strip(),
                actor,
                now,
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise PolicyError(f"影子并丝匣编号重复或非法：{exc}") from exc
    sid = cur.lastrowid
    store.write_journal(
        conn,
        actor,
        "ply.shadow",
        f"shadow:{sid}",
        {
            "shadow_code": code,
            "board_code": board["board_code"],
            "board_graded": 1 if graded else 0,
            "reason": reason,
            "lock_name": LOCK_NAME,
        },
    )
    conn.commit()
    return get_shadow(conn, sid)


# ---------- 确认后原子升正（唯一正式写口） ----------

def promote_shadow(
    conn,
    *,
    shadow_id: int,
    actor: str,
    plan_code: str | None = None,
) -> dict:
    """影子项 → 正式并丝栏的原子升正。

    持「判级并丝锁」→ 重读影子/黑板 → 判级齐套闸 → 同事务写正式栏 + 回写影子。
    闸失败或任何写入异常都回滚，正式栏零增；锁由 finally 释放。
    """
    holder = f"ply-promote:{actor}:{secrets.token_hex(6)}"
    mutex.acquire_exclusive(conn, LOCK_NAME, holder)
    try:
        shadow = get_shadow(conn, shadow_id)
        if not shadow:
            raise LookupError("影子并丝项不存在")
        if shadow.get("status") == "已升正":
            raise PolicyError(f"影子项 {shadow['shadow_code']} 已升正，禁止重复升正")
        if shadow.get("status") == "已作废":
            raise PolicyError(f"影子项 {shadow['shadow_code']} 已作废，禁止升正")

        board = board_grade_flow.get_board(conn, shadow["board_id"])
        if not board:
            raise LookupError("影子项关联的黑板条干记录不存在")

        # 判级齐套闸（甲口径硬边界）：章未落一律拒写正式栏，事务回滚、正式栏零增。
        assert_board_grading_complete(board)

        now = _now()
        code = (plan_code or "").strip() or f"PL-{board['board_code']}-{secrets.token_hex(3)}"
        try:
            cur = conn.execute(
                """
                INSERT INTO ply_plans(
                    plan_code, board_id, board_code, shift, ply_spec, scheduled_slot,
                    grade_snapshot, grade_token, source_shadow_id, status, operator,
                    created_at, promoted_at)
                VALUES (?,?,?,?,?,?,?,?,?, '已排', ?, ?, ?)
                """,
                (
                    code,
                    board["id"],
                    board["board_code"],
                    shadow.get("shift") or board.get("shift", ""),
                    shadow.get("ply_spec") or "2合1",
                    shadow.get("scheduled_slot", ""),
                    board["grade"],
                    board["grade_token"],
                    shadow["id"],
                    actor,
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise PolicyError(f"正式并丝计划编号重复或非法：{exc}") from exc
        plan_id = cur.lastrowid

        conn.execute(
            """
            UPDATE ply_shadow_box
               SET status='已升正', formal_plan_id=?, promoted_at=?
             WHERE id=?
            """,
            (plan_id, now, shadow_id),
        )
        store.write_journal(
            conn,
            actor,
            "ply.promote",
            f"ply-plan:{plan_id}",
            {
                "plan_code": code,
                "shadow_code": shadow["shadow_code"],
                "board_code": board["board_code"],
                "grade_snapshot": board["grade"],
                "grade_token": board["grade_token"],
                "lock_name": LOCK_NAME,
                "guard": "未判级禁入正式并丝；齐套闸与正式写入同事务",
            },
        )
        conn.commit()
        return get_plan(conn, plan_id)
    except Exception:
        conn.rollback()
        raise
    finally:
        mutex.release_owner(conn, LOCK_NAME, holder)


# ---------- 并丝页/总览读模型（乙页面分栏的事实源） ----------

def _latest_shadow_map(conn) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for s in list_shadows(conn):
        out.setdefault(s["board_id"], s)
    return out


def ply_board(conn) -> dict:
    boards = board_grade_flow.list_boards(conn)
    shadow_map = _latest_shadow_map(conn)
    board_view = []
    for b in boards:
        sh = shadow_map.get(b["id"])
        board_view.append(
            board_grade_flow.board_view_row(
                b, shadow_status=sh["status"] if sh else None
            )
        )

    shadows = list_shadows(conn)
    formal = []
    for p in list_formal(conn):
        gate_ok = bool((p.get("grade_snapshot") or "").strip() and (p.get("grade_token") or "").strip())
        formal.append({**p, "gate_ok": gate_ok, "violation": not gate_ok})

    ungraded = sum(1 for b in boards if not board_grade_flow.is_graded(b))
    shadow_pending = sum(1 for s in shadows if s["status"] == "影子待排")
    return {
        "lock_name": LOCK_NAME,
        "guard": GUARD_TEXT,
        "all_clear": ungraded == 0,
        "counts": {
            "total_boards": len(boards),
            "graded": len(boards) - ungraded,
            "ungraded": ungraded,
            "formal": len(formal),
            "shadow_pending": shadow_pending,
        },
        "board_view": board_view,
        "shadows": shadows,
        "formal": formal,
    }

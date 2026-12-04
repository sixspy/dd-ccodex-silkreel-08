"""silkreel-08 · 黑板条干判级服务。

职责边界：
- 登记辛班（及甲/乙/丙班）黑板条干样数据；
- 判级落章：等级结论 + 判级章 token + 落章时间/判级员，缺一即“未判级”；
- 产出并丝判定投影（can_formal_ply / badge / tone），是并丝页“假绿”口径的
  唯一服务端事实源。

判级落章与并丝升正共用 mutex.BOARD_PLY_LOCK_NAME（「判级并丝锁」），
保证“判级章落”与“正式并丝写入”在并发下不互相穿透。
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from backend import mutex, store
from backend.policy import PolicyError
from backend.silk_rules import BOARD_GRADES, BOARD_SHIFTS, board_grade_from_metrics


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def list_boards(conn) -> list[dict]:
    return store.fetchall(
        conn, "SELECT * FROM board_grades ORDER BY id DESC"
    )


def get_board(conn, board_id: int) -> dict | None:
    return store.fetchone(conn, "SELECT * FROM board_grades WHERE id=?", (board_id,))


def get_board_by_code(conn, board_code: str) -> dict | None:
    return store.fetchone(
        conn, "SELECT * FROM board_grades WHERE board_code=?", (board_code,)
    )


def record_board(
    conn,
    *,
    board_code: str,
    shift: str,
    lane: str,
    evenness_cv: float,
    thin_places: int,
    thick_places: int,
    neps: int,
    board_blocks: int,
    note: str,
    actor: str,
) -> dict:
    """登记一块黑板条干样。登记时只有条干数据，判级章未落（graded=0）。"""
    board_code = (board_code or "").strip()
    if not board_code:
        raise PolicyError("黑板编号不能为空")
    if shift not in BOARD_SHIFTS:
        raise PolicyError(f"班次非法，须为 {'/'.join(BOARD_SHIFTS)}")
    if evenness_cv < 0 or thin_places < 0 or thick_places < 0 or neps < 0:
        raise PolicyError("条干指标不得为负")
    if get_board_by_code(conn, board_code):
        raise PolicyError(f"黑板编号 {board_code} 已登记，禁止重复")
    now = _now()
    cur = conn.execute(
        """
        INSERT INTO board_grades(
            board_code, shift, lane, evenness_cv, thin_places, thick_places, neps,
            board_blocks, grade, graded, grade_token, graded_at, grader, note, created_at)
        VALUES (?,?,?,?,?,?,?,?, '', 0, '', '', '', ?, ?)
        """,
        (
            board_code,
            shift,
            (lane or "").strip(),
            float(evenness_cv),
            int(thin_places),
            int(thick_places),
            int(neps),
            int(board_blocks or 10),
            (note or "").strip(),
            now,
        ),
    )
    bid = cur.lastrowid
    store.write_journal(
        conn,
        actor,
        "board.record",
        f"board:{bid}",
        {
            "board_code": board_code,
            "shift": shift,
            "evenness_cv": evenness_cv,
            "suggested_grade": board_grade_from_metrics(
                float(evenness_cv), int(thin_places), int(thick_places), int(neps)
            ),
        },
    )
    conn.commit()
    return get_board(conn, bid)


def grade_board(conn, board_id: int, grade: str, actor: str) -> dict:
    """判级落章：写入等级与判级章凭证。已落章禁止重复判级。

    临界区持「判级并丝锁」（一次性持锁令牌），与并丝升正互斥；落章更新与
    流水在同一事务提交。
    """
    board = get_board(conn, board_id)
    if not board:
        raise LookupError("黑板条干记录不存在")
    grade = (grade or "").strip()
    if grade not in BOARD_GRADES:
        raise PolicyError(f"判级等级非法，须为 {'/'.join(BOARD_GRADES)}")
    if int(board.get("graded") or 0) == 1 and board.get("grade_token"):
        raise PolicyError(f"黑板 {board['board_code']} 已判级落章（{board['grade']}），禁止重复判级")

    holder = f"board-grade:{actor}:{secrets.token_hex(6)}"
    mutex.acquire_exclusive(conn, mutex.BOARD_PLY_LOCK_NAME, holder)
    try:
        # 持锁后重读，防止与升正/重复判级并发穿透。
        fresh = get_board(conn, board_id)
        if not fresh:
            raise LookupError("黑板条干记录不存在")
        if int(fresh.get("graded") or 0) == 1 and fresh.get("grade_token"):
            raise PolicyError("黑板已判级落章，禁止重复判级")
        now = _now()
        token = f"PBSTAMP-{secrets.token_hex(10)}"
        conn.execute(
            """
            UPDATE board_grades
               SET grade=?, graded=1, grade_token=?, graded_at=?, grader=?
             WHERE id=?
            """,
            (grade, token, now, actor, board_id),
        )
        store.write_journal(
            conn,
            actor,
            "board.grade",
            f"board:{board_id}",
            {
                "board_code": fresh["board_code"],
                "grade": grade,
                "grade_token": token,
                "lock_name": mutex.BOARD_PLY_LOCK_NAME,
            },
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        mutex.release_owner(conn, mutex.BOARD_PLY_LOCK_NAME, holder)
    return get_board(conn, board_id)


def is_graded(board: dict | None) -> bool:
    """判级齐套口径：graded 标志 + 等级结论 + 判级章凭证三者齐备。"""
    return bool(
        board
        and int(board.get("graded") or 0) == 1
        and (board.get("grade") or "").strip()
        and (board.get("grade_token") or "").strip()
    )


def board_view_row(board: dict, *, shadow_status: str | None = None) -> dict:
    """并丝页/总览共用的判定投影（服务端单一事实源，前端只负责着色）。"""
    graded = is_graded(board)
    grade = (board.get("grade") or "").strip()
    if not graded:
        tone = "block"
        badge = "未判级·判级章未落"
        can_formal = False
    elif grade == "等外":
        tone = "warn"
        badge = f"已判级·{grade}（等外慎入）"
        can_formal = True  # 已落章即过“判级齐套闸”；质量取舍由工艺确认负责
    else:
        tone = "ok"
        badge = f"已判级·{grade}·章已落"
        can_formal = True
    return {
        "id": board["id"],
        "board_code": board["board_code"],
        "shift": board.get("shift", ""),
        "lane": board.get("lane", ""),
        "evenness_cv": board.get("evenness_cv", 0),
        "thin_places": board.get("thin_places", 0),
        "thick_places": board.get("thick_places", 0),
        "neps": board.get("neps", 0),
        "grade": grade,
        "graded": 1 if graded else 0,
        "grade_token": board.get("grade_token", ""),
        "grader": board.get("grader", ""),
        "graded_at": board.get("graded_at", ""),
        "note": board.get("note", ""),
        "can_formal_ply": can_formal,
        "eligible": can_formal,
        "tone": tone,
        "badge": badge,
        "shadow_status": shadow_status,
    }


def board_board(conn) -> dict:
    rows = list_boards(conn)
    graded = sum(1 for r in rows if is_graded(r))
    return {
        "total": len(rows),
        "graded": graded,
        "ungraded": len(rows) - graded,
        "rows": [board_view_row(r) for r in rows],
    }

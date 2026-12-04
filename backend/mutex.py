"""缫丝写口互斥。"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from backend import store

# silkreel-08 主链路锁名（任务卡指定，必须逐字一致）：
# 黑板条干判级 → 并丝计划升正临界区共用这一把锁。
BOARD_PLY_LOCK_NAME = "判级并丝锁"


def acquire(conn, lock_name: str, actor: str, ttl_seconds: int = 120) -> dict:
    now = datetime.now(timezone.utc)
    held = store.fetchone(conn, "SELECT * FROM mutex_holders WHERE lock_name=?", (lock_name,))
    if held and held["holder"] != actor:
        exp = held.get("expires_at")
        if exp and datetime.fromisoformat(exp) > now:
            conn.execute(
                "INSERT INTO mutex_traces(lock_name, actor, outcome, created_at) VALUES (?,?,?,?)",
                (lock_name, actor, "lost", now.isoformat()),
            )
            conn.commit()
            raise HTTPException(status_code=409, detail="互斥锁被占用")
    gen = (int(held["generation"]) + 1) if held else 1
    expires = (now + timedelta(seconds=ttl_seconds)).isoformat()
    conn.execute(
        """
        INSERT INTO mutex_holders(lock_name, holder, generation, expires_at)
        VALUES (?,?,?,?)
        ON CONFLICT(lock_name) DO UPDATE SET
          holder=excluded.holder,
          generation=excluded.generation,
          expires_at=excluded.expires_at
        """,
        (lock_name, actor, gen, expires),
    )
    conn.execute(
        "INSERT INTO mutex_traces(lock_name, actor, outcome, created_at) VALUES (?,?,?,?)",
        (lock_name, actor, "won", now.isoformat()),
    )
    conn.commit()
    return {"lock_name": lock_name, "holder": actor, "generation": gen, "expires_at": expires}


def release(conn, lock_name: str, actor: str) -> dict:
    held = store.fetchone(conn, "SELECT * FROM mutex_holders WHERE lock_name=?", (lock_name,))
    if not held:
        return {"ok": True}
    if held["holder"] != actor:
        raise HTTPException(status_code=403, detail="非持锁人")
    conn.execute("DELETE FROM mutex_holders WHERE lock_name=?", (lock_name,))
    conn.commit()
    return {"ok": True}


def require_holder(conn, lock_name: str, actor: str) -> dict:
    held = store.fetchone(conn, "SELECT * FROM mutex_holders WHERE lock_name=?", (lock_name,))
    if not held or held["holder"] != actor:
        raise HTTPException(status_code=409, detail="未持锁不得写正式行")
    return held


def list_state(conn) -> dict:
    return {
        "holders": store.fetchall(conn, "SELECT * FROM mutex_holders"),
        "traces": store.fetchall(
            conn, "SELECT * FROM mutex_traces ORDER BY id DESC LIMIT 80"
        ),
    }


def _trace(conn, lock_name: str, actor: str, outcome: str, now: datetime) -> None:
    conn.execute(
        "INSERT INTO mutex_traces(lock_name, actor, outcome, created_at) VALUES (?,?,?,?)",
        (lock_name, actor, outcome, now.isoformat()),
    )


def acquire_exclusive(
    conn, lock_name: str, holder: str, ttl_seconds: int = 120
) -> dict:
    """原子独占锁：以 mutex_holders 主键 INSERT 作为互斥裁决。

    与旧 acquire 的“先 SELECT 再 UPSERT”不同，本原语把双并发首抢的裁决交给
    SQLite 主键冲突，保证同一 lock_name 同一时刻只有一个持锁人（禁止双成）。
    败者写 lost 痕迹并抛 409；过期持锁可被原子接管。holder 必须是每次临界区
    唯一的持锁令牌（调用方生成 nonce），release_owner 只准持锁人释放。
    """
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(seconds=ttl_seconds)).isoformat()
    try:
        conn.execute(
            """
            INSERT INTO mutex_holders(lock_name, holder, generation, expires_at)
            VALUES (?, ?, 1, ?)
            """,
            (lock_name, holder, expires),
        )
    except sqlite3.IntegrityError:
        held = store.fetchone(
            conn, "SELECT * FROM mutex_holders WHERE lock_name=?", (lock_name,)
        )
        active = False
        if held:
            exp = held.get("expires_at")
            active = bool(exp and datetime.fromisoformat(exp) > now)
            if held.get("holder") == holder:
                # 同一持锁令牌重入：刷新租约并记一次 won。
                conn.execute(
                    "UPDATE mutex_holders SET expires_at=? WHERE lock_name=? AND holder=?",
                    (expires, lock_name, holder),
                )
                _trace(conn, lock_name, holder, "won", now)
                conn.commit()
                return {
                    "lock_name": lock_name,
                    "holder": holder,
                    "generation": int(held["generation"]),
                    "expires_at": expires,
                    "reentrant": True,
                }
        if active:
            _trace(conn, lock_name, holder, "lost", now)
            conn.commit()
            raise HTTPException(
                status_code=409,
                detail=f"「{lock_name}」被占用，并发写口落败，禁止双成",
            )
        # 持锁已过期：原子接管（带 expires_at 条件，rowcount=0 说明被别人抢先）。
        cur = conn.execute(
            """
            UPDATE mutex_holders
               SET holder=?, generation=generation+1, expires_at=?
             WHERE lock_name=? AND expires_at<=?
            """,
            (holder, expires, lock_name, now.isoformat()),
        )
        if cur.rowcount != 1:
            _trace(conn, lock_name, holder, "lost", now)
            conn.commit()
            raise HTTPException(
                status_code=409,
                detail=f"「{lock_name}」争用失败，禁止双成",
            )
    _trace(conn, lock_name, holder, "won", now)
    conn.commit()
    return {
        "lock_name": lock_name,
        "holder": holder,
        "generation": 1,
        "expires_at": expires,
        "reentrant": False,
    }


def release_owner(conn, lock_name: str, holder: str) -> dict:
    """只允许删除自己持有的锁行；返回是否确实释放。"""
    cur = conn.execute(
        "DELETE FROM mutex_holders WHERE lock_name=? AND holder=?",
        (lock_name, holder),
    )
    now = datetime.now(timezone.utc)
    _trace(conn, lock_name, holder, "released", now)
    conn.commit()
    return {"ok": cur.rowcount == 1, "released_rows": cur.rowcount}
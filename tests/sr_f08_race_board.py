"""sr_f08 · 争用分栏：「判级并丝锁」并发双请求不得双成。

事故放大点：辛班两个并丝写口并发冲击同一条「未判级/待升正」黑板时，
若锁是“先查后写”的非原子实现，两个请求都会拿到锁（双成），各自写入一条
正式并丝计划——这正是“判级并丝锁双成”必须变红的情形。

本文件在真实线程 + 独立 SQLite 连接上断言：
1. 锁名常量精确为「判级并丝锁」，且 acquire_exclusive 为原子互斥：
   两个并发持锁请求恰有一个成功、一个 409，痕迹一 won 一 lost；
2. 两个并发“影子升正”请求最终只产生一条正式升正行，影子只升正一次。

HTTP 层双请求演示由仓库根目录 race_sr_f08_board.py 承担（真实 uvicorn +
两个并发 HTTP 请求）。红灯要求：实现前 mutex.acquire_exclusive 与
board/ply 服务均不存在，本文件必须先红。
"""
from __future__ import annotations

import threading

from fastapi import HTTPException

from backend import mutex, store
from backend.policy import PolicyError
from sr_f08_support import LOCK_NAME, load_fixture, plant_incident


def test_lock_name_is_exact():
    assert getattr(mutex, "BOARD_PLY_LOCK_NAME", None) == LOCK_NAME


def test_atomic_lock_double_acquire_only_one_wins(tmp_path):
    """同一锁名两个并发 acquire_exclusive：禁止双成。"""
    db_path = tmp_path / "race_lock.db"
    boot = store.bootstrap(db_path)
    boot.close()

    outcomes: list[tuple[int, str]] = []
    failures: list[tuple[int, int, str]] = []
    barrier = threading.Barrier(2)

    def worker(idx: int) -> None:
        conn = store.open_db(db_path)
        try:
            barrier.wait(timeout=10)
            try:
                info = mutex.acquire_exclusive(conn, LOCK_NAME, f"race-holder-{idx}")
                outcomes.append((idx, info["holder"]))
            except HTTPException as exc:
                failures.append((idx, exc.status_code, str(exc.detail)))
        finally:
            conn.close()

    threads = [threading.Thread(target=worker, args=(i,), name=f"lock-{i}") for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
        assert not t.is_alive(), "锁争用线程超时未结束"

    assert len(outcomes) == 1, f"锁双成/零成: outcomes={outcomes} failures={failures}"
    assert len(failures) == 1, failures
    assert failures[0][1] == 409, failures
    assert "判级并丝锁" in failures[0][2] or "互斥锁" in failures[0][2]

    check = store.open_db(db_path)
    try:
        traces = store.fetchall(
            check,
            "SELECT outcome, COUNT(*) AS n FROM mutex_traces WHERE lock_name=? GROUP BY outcome",
            (LOCK_NAME,),
        )
        holders = store.fetchall(check, "SELECT holder FROM mutex_holders WHERE lock_name=?", (LOCK_NAME,))
    finally:
        check.close()
    counts = {r["outcome"]: int(r["n"]) for r in traces}
    assert counts.get("won") == 1, counts
    assert counts.get("lost") == 1, counts
    # 胜者最终释放（release_owner 由业务 finally 调用；本裸锁用例手动释放）
    winner_holder = outcomes[0][1]
    rel = store.open_db(db_path)
    try:
        mutex.release_owner(rel, LOCK_NAME, winner_holder)
        left = store.fetchall(rel, "SELECT holder FROM mutex_holders WHERE lock_name=?", (LOCK_NAME,))
        assert left == []
    finally:
        rel.close()


def test_concurrent_promote_produces_single_formal_row(tmp_path):
    """两个并发升正请求：恰一个成功，正式栏对该板只多一条升正行。"""
    db_path = tmp_path / "race_ply.db"
    setup = store.bootstrap(db_path)
    fx = load_fixture()
    incident = plant_incident(setup, fx)

    from backend import board_grade_flow, ply_plan_flow

    # 争用焦点放在升正临界区：先把事故板判级落章，使齐套闸通过。
    board_grade_flow.grade_board(setup, incident["board_id"], "一", actor="辛班判级员")
    shadow = ply_plan_flow.stage_shadow(
        setup,
        board_id=incident["board_id"],
        ply_spec="2合1",
        scheduled_slot="辛班-并丝台1",
        actor="辛班- staging",
    )
    shadow_id = shadow["id"]
    setup.close()

    successes: list[tuple[int, int, str]] = []
    loser_status: list[int] = []
    barrier = threading.Barrier(2)

    def worker(idx: int) -> None:
        conn = store.open_db(db_path)
        try:
            barrier.wait(timeout=10)
            try:
                row = ply_plan_flow.promote_shadow(
                    conn, shadow_id=shadow_id, actor=f"辛班工位{idx}"
                )
                successes.append((idx, row["id"], row["plan_code"]))
            except HTTPException as exc:
                loser_status.append(int(exc.status_code))
            except PolicyError:
                # 若胜者极快完成并释放锁，败者可能在闸后撞到“已升正”。
                loser_status.append(400)
        finally:
            conn.close()

    threads = [threading.Thread(target=worker, args=(i,), name=f"promote-{i}") for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
        assert not t.is_alive(), "升正争用线程超时未结束"

    # 关键红断言：禁止双成——只能有一个升正成功。
    assert len(successes) == 1, f"并发升正双成: successes={successes} loser={loser_status}"
    assert len(loser_status) == 1, f"应有且仅有一个败者: {loser_status}"
    assert loser_status[0] in (400, 409), loser_status

    check = store.open_db(db_path)
    try:
        formal_for_board = check.execute(
            "SELECT COUNT(*) AS c FROM ply_plans WHERE board_id=?",
            (incident["board_id"],),
        ).fetchone()["c"]
        shadow_row = store.fetchone(
            check,
            "SELECT status, formal_plan_id FROM ply_shadow_box WHERE id=?",
            (shadow_id,),
        )
        traces = store.fetchall(
            check,
            "SELECT outcome, COUNT(*) AS n FROM mutex_traces WHERE lock_name=? GROUP BY outcome",
            (LOCK_NAME,),
        )
        holder_rows = store.fetchall(
            check, "SELECT holder FROM mutex_holders WHERE lock_name=?", (LOCK_NAME,)
        )
    finally:
        check.close()

    # 夹具事故行 1 条 + 唯一升正行 1 条；绝不能因双请求多出正式行。
    assert int(formal_for_board) == 2, formal_for_board
    assert shadow_row["status"] == "已升正"
    assert shadow_row["formal_plan_id"] == successes[0][1]
    counts = {r["outcome"]: int(r["n"]) for r in traces}
    assert counts.get("won", 0) >= 1
    assert holder_rows == [] or all(h["holder"] for h in holder_rows)  # 临界区结束应释放

#!/usr/bin/env python3
"""silkreel-08 · 并发双请求脚本 race_sr_f08_board。

复现/压测主链路「黑板条干未判级禁入并丝计划」的争用点：
辛班同一块已判级黑板的同一个影子并丝项，被两个并发请求同时“确认升正”，
临界区由锁「判级并丝锁」(mutex.BOARD_PLY_LOCK_NAME) 保护。

裁决口径（与 tests/sr_f08_race_board.py 一致）：
  - 两个并发升正请求至多一个 200（禁止锁双成 / 禁止两条正式计划）；
  - 败者必须拿到 409（锁占用）或 400（胜者已升正）；
  - 该黑板在正式并丝栏恰好 1 行，影子项恰好升正一次；
  - 锁痕迹里 won/lost 可查，临界区结束后锁行释放。

默认模式：在临时目录起独立 SQLite + 真实 uvicorn（随机端口），
**不读写仓库 data/silkreel.db、不动账号**。
可选 `--base-url http://127.0.0.1:13340` 指向已运行的服务（由操作者负责库边界）。

用法：
  python race_sr_f08_board.py                 # 自启临时栈跑并发双请求
  python race_sr_f08_board.py --base-url URL  # 打已有服务
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LOCK_NAME = "判级并丝锁"
INCIDENT_PHRASE = "未判级却入并丝计划"


def _free_port() -> int:
    import socket

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
    finally:
        s.close()


def _wait_health(base_url: str, timeout: float = 30.0) -> None:
    import httpx

    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            r = httpx.get(base_url + "/api/health", timeout=2.0)
            if r.status_code == 200 and r.json().get("ok"):
                return
        except Exception as exc:  # 服务还没起来
            last = exc
        time.sleep(0.25)
    raise RuntimeError(f"服务未在 {timeout}s 内就绪: {last}")


def _start_server(db_path: Path):
    os.environ["SILKREEL_DB"] = str(db_path)
    import uvicorn

    import app as app_mod

    port = _free_port()
    config = uvicorn.Config(app_mod.app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="race-uvicorn", daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    _wait_health(base_url)
    return server, base_url


def _dual_promote(base_url: str, token: str, shadow_id: int):
    import httpx

    headers = {"Authorization": f"Bearer {token}"}
    barrier = threading.Barrier(2)
    results: list[dict] = []

    def one(idx: int) -> None:
        barrier.wait(timeout=15)
        try:
            with httpx.Client(base_url=base_url, timeout=30.0) as client:
                r = client.post(f"/api/ply-shadows/{shadow_id}/promote", headers=headers, json={})
                try:
                    body = r.json()
                except Exception:
                    body = {"raw": r.text}
                results.append({"idx": idx, "status": r.status_code, "body": body})
        except Exception as exc:  # 网络层异常也要进裁决
            results.append({"idx": idx, "status": -1, "body": {"error": repr(exc)}})

    threads = [threading.Thread(target=one, args=(i,), name=f"dual-{i}") for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=40)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="silkreel-08 判级并丝锁并发双请求")
    parser.add_argument("--base-url", default="", help="已运行服务地址；缺省则自启临时栈")
    args = parser.parse_args()

    print("=" * 72)
    print(f"silkreel-08 并发双请求：事故口径「{INCIDENT_PHRASE}」")
    print(f"锁名：{LOCK_NAME}")
    print("=" * 72)

    tmp_dir = None
    server = None
    db_path = None
    if args.base_url:
        base_url = args.base_url.rstrip("/")
        _wait_health(base_url)
        print(f"[mode] 复用已有服务 {base_url}（不创建临时库）")
    else:
        tmp_dir = Path(tempfile.mkdtemp(prefix="sr_f08_race_"))
        db_path = tmp_dir / "race_sr_f08.db"
        server, base_url = _start_server(db_path)
        print(f"[mode] 自启临时栈 {base_url} db={db_path}")

    try:
        import httpx

        with httpx.Client(base_url=base_url, timeout=30.0) as client:
            login = client.post(
                "/api/login", json={"login_name": "reeler", "password": "silk-demo"}
            )
            login.raise_for_status()
            token = login.json()["token"]
            headers = {"Authorization": f"Bearer {token}"}

            stamp = time.strftime("%m%d%H%M%S")
            board_code = f"HB-RACE-{stamp}"
            b = client.post(
                "/api/board-grades",
                headers=headers,
                json={
                    "board_code": board_code,
                    "shift": "辛班",
                    "lane": "辛列并发台",
                    "evenness_cv": 17.4,
                    "thin_places": 9,
                    "thick_places": 5,
                    "neps": 18,
                    "board_blocks": 10,
                    "note": "race_sr_f08_board 并发脚本",
                },
            )
            b.raise_for_status()
            board_id = b.json()["id"]
            print(f"[seed] 黑板 {board_code} id={board_id} 已登记（未判级）")

            g = client.post(f"/api/board-grades/{board_id}/grade", headers=headers, json={"grade": "一"})
            g.raise_for_status()
            print(f"[seed] 判级落章 grade=一 token={g.json()['grade_token']}")

            s = client.post(
                "/api/ply-shadows",
                headers=headers,
                json={"board_id": board_id, "ply_spec": "2合1", "scheduled_slot": "辛班-并丝台1"},
            )
            s.raise_for_status()
            shadow_id = s.json()["id"]
            print(f"[seed] 影子并丝项 id={shadow_id} code={s.json()['shadow_code']} 状态={s.json()['status']}")

            print("[race] 同时发出两个 promote 双请求 …")
            results = _dual_promote(base_url, token, shadow_id)
            results_sorted = sorted(results, key=lambda x: x["idx"])
            for r in results_sorted:
                detail = r["body"].get("detail") or r["body"].get("plan_code") or r["body"]
                print(f"  请求{r['idx']}: HTTP {r['status']} -> {json.dumps(detail, ensure_ascii=False)}")

            plans = client.get("/api/ply-plans", headers=headers).json()
            board_plans = [p for p in plans if p["board_code"] == board_code]
            mx = client.get("/api/mutex", headers=headers).json()
            lock_traces = [t for t in mx.get("traces", []) if t["lock_name"] == LOCK_NAME][:10]
            lock_holders = [h for h in mx.get("holders", []) if h["lock_name"] == LOCK_NAME]

        successes = [r for r in results if r["status"] == 200]
        rejections = [r for r in results if r["status"] in (400, 409)]
        double_success = len(successes) >= 2

        print("-" * 72)
        print(f"[verdict] 成功请求数={len(successes)} 被拒请求数={len(rejections)} "
              f"该黑板正式计划行数={len(board_plans)} 锁残留持锁={len(lock_holders)}")
        print("[lock traces] " + " | ".join(f"{t['actor']}·{t['outcome']}" for t in lock_traces))

        db_trace_counts = None
        if db_path and db_path.is_file():
            conn = sqlite3.connect(str(db_path))
            try:
                db_formal = conn.execute(
                    "SELECT COUNT(*) FROM ply_plans WHERE board_code=?", (board_code,)
                ).fetchone()[0]
                db_traces = conn.execute(
                    "SELECT outcome, COUNT(*) FROM mutex_traces WHERE lock_name=? GROUP BY outcome",
                    (LOCK_NAME,),
                ).fetchall()
                db_holders = conn.execute(
                    "SELECT COUNT(*) FROM mutex_holders WHERE lock_name=?", (LOCK_NAME,)
                ).fetchone()[0]
                db_trace_counts = dict(db_traces)
            finally:
                conn.close()
            print(f"[db] 临时库正式行={db_formal} 锁痕迹={db_trace_counts} 残留锁行={db_holders}")
            assert db_formal == 1, "正式并丝栏必须恰好一行（禁止双成）"
            assert db_holders == 0, "临界区结束后锁必须释放"

        ok = (
            len(successes) == 1
            and len(rejections) == 1
            and not double_success
            and len(board_plans) == 1
            and board_plans[0]["grade_snapshot"] == "一"
        )
        if ok:
            print("RACE_OK：「判级并丝锁」拦住双成，并发升正只落一条正式并丝计划。")
            return 0
        print("RACE_FAIL：检测到锁双成或正式栏重复写入，三红中的争用红灯未被守住！")
        return 1
    finally:
        if server is not None:
            server.should_exit = True
            time.sleep(0.5)
        if tmp_dir is not None:
            # 保留临时库路径以便排查时手动查看；不自动删除。
            print(f"[cleanup] 临时栈目录保留于 {tmp_dir}")


if __name__ == "__main__":
    raise SystemExit(main())

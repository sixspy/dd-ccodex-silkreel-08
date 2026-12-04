"""SQLite：缫丝煮茧台表结构、种子装载、流水账。"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "silkreel.db"
SEED = ROOT / "fixtures" / "seed.json"


def resolve_db() -> Path:
    env = os.environ.get("SILKREEL_DB")
    return Path(env) if env else DEFAULT_DB


def open_db(path: Path | None = None) -> sqlite3.Connection:
    p = path or resolve_db()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


DDL = """
CREATE TABLE IF NOT EXISTS staff_accounts (
  id INTEGER PRIMARY KEY,
  login_name TEXT NOT NULL UNIQUE,
  pass_hash TEXT NOT NULL,
  display TEXT NOT NULL,
  role_code TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cocoon_batches (
  id INTEGER PRIMARY KEY,
  batch_code TEXT NOT NULL UNIQUE,
  origin_hall TEXT NOT NULL,
  sort_grade TEXT NOT NULL DEFAULT '待分',
  gross_kg REAL NOT NULL,
  net_kg REAL NOT NULL,
  locked INTEGER NOT NULL DEFAULT 0,
  lock_token TEXT DEFAULT '',
  locked_at TEXT DEFAULT '',
  sorter TEXT DEFAULT '',
  note TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sort_lines (
  id INTEGER PRIMARY KEY,
  batch_id INTEGER NOT NULL REFERENCES cocoon_batches(id),
  line_no INTEGER NOT NULL,
  cage_count INTEGER NOT NULL,
  upper_grade TEXT NOT NULL,
  defect_pct REAL NOT NULL DEFAULT 0,
  weighed_kg REAL NOT NULL,
  recorded_at TEXT NOT NULL,
  UNIQUE(batch_id, line_no)
);

CREATE TABLE IF NOT EXISTS cook_sessions (
  id INTEGER PRIMARY KEY,
  session_code TEXT NOT NULL UNIQUE,
  batch_id INTEGER NOT NULL REFERENCES cocoon_batches(id),
  bath_lane TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '煮茧中',
  closed INTEGER NOT NULL DEFAULT 0,
  closed_at TEXT DEFAULT '',
  target_cycles INTEGER NOT NULL DEFAULT 3,
  operator TEXT DEFAULT '',
  note TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cook_cycles (
  id INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES cook_sessions(id),
  cycle_no INTEGER NOT NULL,
  soak_minutes INTEGER NOT NULL,
  steam_c REAL NOT NULL,
  reel_rpm REAL NOT NULL,
  recorded_at TEXT NOT NULL,
  UNIQUE(session_id, cycle_no)
);

CREATE TABLE IF NOT EXISTS denier_curves (
  id INTEGER PRIMARY KEY,
  curve_code TEXT NOT NULL UNIQUE,
  session_id INTEGER NOT NULL REFERENCES cook_sessions(id),
  spindle_lane TEXT NOT NULL,
  avg_denier REAL NOT NULL,
  cv_pct REAL NOT NULL,
  sealed INTEGER NOT NULL DEFAULT 0,
  seal_token TEXT DEFAULT '',
  sealed_at TEXT DEFAULT '',
  is_shadow INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT '草稿',
  operator TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS denier_points (
  id INTEGER PRIMARY KEY,
  curve_id INTEGER NOT NULL REFERENCES denier_curves(id),
  seq INTEGER NOT NULL,
  denier REAL NOT NULL,
  tension_cn REAL NOT NULL,
  source TEXT NOT NULL DEFAULT '人工',
  captured_at TEXT NOT NULL,
  UNIQUE(curve_id, seq)
);

CREATE TABLE IF NOT EXISTS bobbin_spools (
  id INTEGER PRIMARY KEY,
  spool_code TEXT NOT NULL UNIQUE,
  session_id INTEGER NOT NULL REFERENCES cook_sessions(id),
  curve_id INTEGER REFERENCES denier_curves(id),
  gross_g REAL NOT NULL,
  tare_g REAL NOT NULL,
  net_g REAL NOT NULL,
  length_m REAL NOT NULL,
  status TEXT NOT NULL DEFAULT '落丝中',
  wound_at TEXT NOT NULL,
  operator TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS cohesion_checks (
  id INTEGER PRIMARY KEY,
  check_code TEXT NOT NULL UNIQUE,
  spool_id INTEGER NOT NULL REFERENCES bobbin_spools(id),
  curve_id INTEGER NOT NULL REFERENCES denier_curves(id),
  cohesion_n REAL NOT NULL,
  cut_mm REAL NOT NULL,
  qualified INTEGER NOT NULL DEFAULT 0,
  is_formal INTEGER NOT NULL DEFAULT 0,
  is_shadow INTEGER NOT NULL DEFAULT 0,
  cert_grade TEXT DEFAULT '',
  operator TEXT DEFAULT '',
  checked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skein_lots (
  id INTEGER PRIMARY KEY,
  lot_code TEXT NOT NULL UNIQUE,
  check_id INTEGER NOT NULL REFERENCES cohesion_checks(id),
  gross_kg REAL NOT NULL,
  net_kg REAL NOT NULL,
  remaining_m REAL NOT NULL,
  warehouse_slot TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '在库',
  stored_at TEXT NOT NULL,
  operator TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ship_manifests (
  id INTEGER PRIMARY KEY,
  manifest_code TEXT NOT NULL UNIQUE,
  lot_id INTEGER NOT NULL REFERENCES skein_lots(id),
  check_id INTEGER NOT NULL REFERENCES cohesion_checks(id),
  ship_kg REAL NOT NULL,
  deducted_m REAL NOT NULL,
  remaining_m_after REAL NOT NULL,
  consignee TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '待发',
  shipped_at TEXT DEFAULT '',
  operator TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mutex_holders (
  lock_name TEXT PRIMARY KEY,
  holder TEXT NOT NULL,
  generation INTEGER NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mutex_traces (
  id INTEGER PRIMARY KEY,
  lock_name TEXT NOT NULL,
  actor TEXT NOT NULL,
  outcome TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_journal (
  id INTEGER PRIMARY KEY,
  actor TEXT NOT NULL,
  verb TEXT NOT NULL,
  subject TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stub_denier_meter (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  linked INTEGER NOT NULL DEFAULT 0,
  last_denier REAL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS stub_cook_bath (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  linked INTEGER NOT NULL DEFAULT 0,
  last_temp_c REAL,
  updated_at TEXT
);

-- silkreel-08：黑板条干判级（判级章）。graded=1 且 grade/grade_token 非空才算判级齐套。
CREATE TABLE IF NOT EXISTS board_grades (
  id INTEGER PRIMARY KEY,
  board_code TEXT NOT NULL UNIQUE,
  shift TEXT NOT NULL DEFAULT '辛班',
  lane TEXT NOT NULL DEFAULT '',
  evenness_cv REAL NOT NULL DEFAULT 0,
  thin_places INTEGER NOT NULL DEFAULT 0,
  thick_places INTEGER NOT NULL DEFAULT 0,
  neps INTEGER NOT NULL DEFAULT 0,
  board_blocks INTEGER NOT NULL DEFAULT 10,
  grade TEXT NOT NULL DEFAULT '',
  graded INTEGER NOT NULL DEFAULT 0,
  grade_token TEXT NOT NULL DEFAULT '',
  graded_at TEXT NOT NULL DEFAULT '',
  grader TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

-- silkreel-08：正式并丝栏。只有“判级齐套闸 + 原子升正”这一个写口可增行，
-- 未判级不得写入；grade_snapshot/grade_token 为空即旧直写事故行（违规标记）。
CREATE TABLE IF NOT EXISTS ply_plans (
  id INTEGER PRIMARY KEY,
  plan_code TEXT NOT NULL UNIQUE,
  board_id INTEGER NOT NULL REFERENCES board_grades(id),
  board_code TEXT NOT NULL,
  shift TEXT NOT NULL DEFAULT '',
  ply_spec TEXT NOT NULL DEFAULT '2合1',
  scheduled_slot TEXT NOT NULL DEFAULT '',
  grade_snapshot TEXT NOT NULL DEFAULT '',
  grade_token TEXT NOT NULL DEFAULT '',
  source_shadow_id INTEGER,
  status TEXT NOT NULL DEFAULT '已排',
  operator TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  promoted_at TEXT NOT NULL DEFAULT ''
);

-- silkreel-08：影子并丝匣（乙路径暂存）。未判级并丝意图只许在此“影子待排”，
-- 升正前对正式并丝栏零改；确认后在「判级并丝锁」临界区内原子升正。
CREATE TABLE IF NOT EXISTS ply_shadow_box (
  id INTEGER PRIMARY KEY,
  shadow_code TEXT NOT NULL UNIQUE,
  board_id INTEGER NOT NULL REFERENCES board_grades(id),
  board_code TEXT NOT NULL,
  shift TEXT NOT NULL DEFAULT '',
  ply_spec TEXT NOT NULL DEFAULT '2合1',
  scheduled_slot TEXT NOT NULL DEFAULT '',
  board_graded INTEGER NOT NULL DEFAULT 0,
  reason TEXT NOT NULL DEFAULT '未判级·影子待排',
  status TEXT NOT NULL DEFAULT '影子待排',
  note TEXT NOT NULL DEFAULT '',
  formal_plan_id INTEGER,
  operator TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  promoted_at TEXT NOT NULL DEFAULT ''
);
"""


def as_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row else None


def fetchall(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def fetchone(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> dict[str, Any] | None:
    return as_dict(conn.execute(sql, args).fetchone())


def write_journal(
    conn: sqlite3.Connection,
    actor: str,
    verb: str,
    subject: str,
    payload: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO event_journal(actor, verb, subject, payload, created_at) VALUES (?,?,?,?,?)",
        (
            actor,
            verb,
            subject,
            json.dumps(payload or {}, ensure_ascii=False),
            datetime.now(timezone.utc).isoformat(),
        ),
    )


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(DDL)
    conn.commit()


def load_seed(conn: sqlite3.Connection) -> None:
    if fetchone(conn, "SELECT id FROM cocoon_batches LIMIT 1"):
        return
    if not SEED.is_file():
        return
    data = json.loads(SEED.read_text(encoding="utf-8"))
    for u in data.get("staff", []):
        conn.execute(
            "INSERT INTO staff_accounts(login_name, pass_hash, display, role_code) VALUES (?,?,?,?)",
            (u["login_name"], u["pass_hash"], u["display"], u["role_code"]),
        )
    for b in data.get("batches", []):
        conn.execute(
            """INSERT INTO cocoon_batches(
                 batch_code, origin_hall, sort_grade, gross_kg, net_kg,
                 locked, lock_token, locked_at, sorter, note, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                b["batch_code"],
                b["origin_hall"],
                b.get("sort_grade", "待分"),
                b["gross_kg"],
                b["net_kg"],
                b.get("locked", 0),
                b.get("lock_token", ""),
                b.get("locked_at", ""),
                b.get("sorter", ""),
                b.get("note", ""),
                b["created_at"],
            ),
        )
    for sl in data.get("sort_lines", []):
        conn.execute(
            """INSERT INTO sort_lines(batch_id, line_no, cage_count, upper_grade,
                                      defect_pct, weighed_kg, recorded_at)
               VALUES (?,?,?,?,?,?,?)""",
            (
                sl["batch_id"],
                sl["line_no"],
                sl["cage_count"],
                sl["upper_grade"],
                sl.get("defect_pct", 0),
                sl["weighed_kg"],
                sl["recorded_at"],
            ),
        )
    for cs in data.get("cook_sessions", []):
        conn.execute(
            """INSERT INTO cook_sessions(
                 session_code, batch_id, bath_lane, status, closed, closed_at,
                 target_cycles, operator, note, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                cs["session_code"],
                cs["batch_id"],
                cs["bath_lane"],
                cs.get("status", "煮茧中"),
                cs.get("closed", 0),
                cs.get("closed_at", ""),
                cs.get("target_cycles", 3),
                cs.get("operator", ""),
                cs.get("note", ""),
                cs["created_at"],
            ),
        )
    conn.execute(
        "INSERT OR IGNORE INTO stub_denier_meter(id, linked, last_denier, updated_at) VALUES (1,0,NULL,NULL)"
    )
    conn.execute(
        "INSERT OR IGNORE INTO stub_cook_bath(id, linked, last_temp_c, updated_at) VALUES (1,0,NULL,NULL)"
    )
    conn.commit()


def bootstrap(path: Path | None = None) -> sqlite3.Connection:
    conn = open_db(path)
    init_schema(conn)
    load_seed(conn)
    return conn
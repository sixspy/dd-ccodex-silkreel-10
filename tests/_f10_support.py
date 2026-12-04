"""sr_f10（silkreel-10）测试共用夹具装载与落库断言助手。

被 tests/sr_f10_door_timer.py、tests/sr_f10_mirage_timer.py、
tests/sr_f10_race_door.py 共用。不是 test_* 模块，不会被 pytest 收集。
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "fixtures" / "sr_f10_door_unlocked.json"


def load_accident_fixture() -> dict[str, Any]:
    """装载夹具「箱门未锁却开保温计时」。"""
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_db_path() -> str:
    """conftest.client 用 monkeypatch 设置的临时库路径。"""
    return os.environ["SILKREEL_DB"]


def raw_conn(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or test_db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 8000")
    return conn


def table_count(conn: sqlite3.Connection, table: str, where: str = "", args: tuple = ()) -> int:
    sql = f"SELECT COUNT(*) AS n FROM {table}"
    if where:
        sql += f" WHERE {where}"
    return int(conn.execute(sql, args).fetchone()["n"])


def formal_timers_for(conn: sqlite3.Connection, box_code: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM hold_timers WHERE box_code=? ORDER BY id", (box_code,)
    ).fetchall()
    return [dict(r) for r in rows]


def lock_rows_for(conn: sqlite3.Connection, surface: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM mutex_holders WHERE lock_name LIKE ? ORDER BY lock_name",
        (f"{surface}%",),
    ).fetchall()
    return [dict(r) for r in rows]


def trace_outcomes(conn: sqlite3.Connection, surface: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM mutex_traces WHERE lock_name LIKE ? ORDER BY id", (f"{surface}%",)
    ).fetchall()
    return [dict(r) for r in rows]


def provision_box(
    client,
    auth: dict[str, str],
    box: dict[str, Any],
    *,
    locked: int | bool | None = None,
    receipt_no: str | None = None,
    feedback_note: str = "sr_f10 夹具上报",
) -> dict[str, Any]:
    """通过现行 API 登记定型箱并上报一次门锁反馈（癸班只认门锁回执）。"""
    payload = {
        "box_code": box["box_code"],
        "box_name": box.get("box_name", ""),
        "shift_code": box.get("shift_code", "癸班"),
        "lane": box.get("lane", ""),
    }
    r = client.post("/api/setting/boxes", headers=auth, json=payload)
    assert r.status_code == 200, f"登记定型箱失败: {r.status_code} {r.text}"

    locked_value = int(box.get("door_locked", 0) if locked is None else locked)
    fb_payload: dict[str, Any] = {
        "locked": bool(locked_value),
        "source": "定型箱门锁回执",
        "note": feedback_note,
    }
    if receipt_no:
        fb_payload["receipt_no"] = receipt_no
    r2 = client.post(
        f"/api/setting/boxes/{box['box_code']}/door-feedback",
        headers=auth,
        json=fb_payload,
    )
    assert r2.status_code == 200, f"门锁回执上报失败: {r2.status_code} {r2.text}"
    return r2.json()


def login(client, login_name: str = "reeler", password: str = "silk-demo") -> dict[str, str]:
    r = client.post("/api/login", json={"login_name": login_name, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}

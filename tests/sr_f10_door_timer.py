"""sr_f10 · 甲路径：箱门闭锁核验 + 正式计时写入 + 校验同事务。

独核句：箱门锁反馈与计时戳同窗，未锁禁开。
落库边界（可断言）：
- 未锁箱发起保温计时 → 400 且明细含「未锁」；正式区 hold_timers 不增行；
- 已锁且持有效门锁回执 → 200，正式计时行同时落 door_receipt_no / door_lock_ts /
  timer_ts，两戳同窗（窗口差极小）；
- 甲为唯一写路径：库中不得存在影子计时表（禁止乙路径双轨）。

本文件先于实现编写，首次运行必须全红（端点/服务尚不存在）。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest

import _f10_support as f10


@pytest.fixture()
def accident():
    return f10.load_accident_fixture()


def _start_timer(client, auth, box_code: str, attempt: dict, *, receipt_no=None):
    body = {
        "timer_code": attempt.get("timer_code", ""),
        "target_minutes": attempt.get("target_minutes", 30),
        "batch_ref": attempt.get("batch_ref", ""),
        "note": attempt.get("note", ""),
    }
    if receipt_no is not None:
        body["receipt_no"] = receipt_no
    return client.post(
        f"/api/setting/boxes/{box_code}/timers", headers=auth, json=body
    )


# ---------------------------------------------------------------------------
# 事故复现：夹具「箱门未锁却开保温计时」
# ---------------------------------------------------------------------------

def test_fixture_declares_unlocked_accident(accident):
    """夹具本身必须把事故状态说死：癸班、未锁箱、强开计时企图。"""
    assert accident["ticket"] == "silkreel-10"
    assert accident["shift_code"] == "癸班"
    assert accident["accident_name"] == "箱门未锁却开保温计时"
    assert accident["chain"] == "定型箱门未锁禁启动保温计时"
    assert accident["chosen_write_path"] == "甲"
    assert accident["box"]["shift_code"] == "癸班"
    assert accident["box"]["door_locked"] == 0
    assert accident["door_feedback"]["locked"] == 0  # JSON 0 即未锁反馈


def test_accident_unlocked_start_must_not_add_formal_timer(client, auth, accident):
    """失败测甲（红）：未锁仍增正式计时即事故——正确系统必须拒写且正式区零增行。"""
    box = accident["box"]
    fb = accident["door_feedback"]
    f10.provision_box(
        client,
        auth,
        box,
        locked=0,
        receipt_no=fb["receipt_no"],
        feedback_note=fb["note"],
    )

    conn = f10.raw_conn()
    try:
        before = f10.formal_timers_for(conn, box["box_code"])
        assert before == []  # 事故前正式区干净
    finally:
        conn.close()

    r = _start_timer(client, auth, box["box_code"], accident["timer_attempt"])

    # 红相断言：若实现放行，这里会是 200 且正式区多一行（未锁仍增正式计时）。
    assert r.status_code == 400, (
        f"未锁箱启动保温计时必须拒写，实际 {r.status_code}: {r.text}；"
        f"缺陷表现=未锁仍增正式计时"
    )
    detail = r.json()["detail"]
    assert "未锁" in detail, f"拒写明细必须点名箱门未锁，实际：{detail}"
    assert "门锁回执" in detail, f"癸班只认门锁回执，明细须含门锁回执口径，实际：{detail}"

    conn = f10.raw_conn()
    try:
        after = f10.formal_timers_for(conn, box["box_code"])
        assert after == [], (
            f"甲路径事务失败必须回滚，正式区不增行；实际新增 {len(after)} 行：{after}"
        )
        assert f10.table_count(conn, "hold_timers") == 0
        # 事故拒写须进当班日志（event_journal），但不得进正式计时区
        rej = conn.execute(
            "SELECT * FROM event_journal WHERE verb='door.timer.reject' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert rej is not None, "未锁拒写应写入当班日志 door.timer.reject"
        assert box["box_code"] in rej["subject"] or box["box_code"] in rej["payload"]
    finally:
        conn.close()


def test_unlocked_start_without_any_receipt_also_rejected(client, auth):
    """从未上报门锁回执的箱子，同样禁止启动（癸班只认门锁回执）。"""
    box = {
        "box_code": "DX-癸-NO-RCP",
        "box_name": "无回执箱",
        "shift_code": "癸班",
        "lane": "定型丙列",
        "door_locked": 0,
    }
    r = client.post("/api/setting/boxes", headers=auth, json=box)
    assert r.status_code == 200, r.text

    r = client.post(
        f"/api/setting/boxes/{box['box_code']}/timers",
        headers=auth,
        json={"target_minutes": 20},
    )
    assert r.status_code == 400
    assert "未锁" in r.json()["detail"] or "回执" in r.json()["detail"]

    conn = f10.raw_conn()
    try:
        assert f10.table_count(conn, "hold_timers", "box_code=?", (box["box_code"],)) == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 甲路径绿相：同事务落正式行，两戳同窗
# ---------------------------------------------------------------------------

def test_locked_door_receipt_and_timer_stamp_share_window_in_one_row(client, auth, accident):
    """已锁 + 有效门锁回执：核验/写入/校验同事务，正式行携带同窗双戳。"""
    happy = accident["locked_happy"]
    f10.provision_box(
        client,
        auth,
        {k: happy[k] for k in ("box_code", "box_name", "shift_code", "lane")},
        locked=1,
        receipt_no=happy["receipt_no"],
    )

    r = client.post(
        f"/api/setting/boxes/{happy['box_code']}/timers",
        headers=auth,
        json={
            "timer_code": happy["timer_code"],
            "target_minutes": happy["target_minutes"],
            "batch_ref": happy["batch_ref"],
            "receipt_no": happy["receipt_no"],
        },
    )
    assert r.status_code == 200, f"已锁箱应可启动，实际 {r.status_code}: {r.text}"
    timer = r.json()
    assert timer["status"] == "计时中"
    assert timer["shift_code"] == "癸班"
    assert timer["door_receipt_no"] == happy["receipt_no"]
    assert timer["door_lock_ts"] and timer["timer_ts"]
    assert timer["operator"] == "reeler"

    lock_ts = datetime.fromisoformat(timer["door_lock_ts"])
    timer_ts = datetime.fromisoformat(timer["timer_ts"])
    gap = abs((timer_ts - lock_ts).total_seconds())
    assert gap <= 5.0, f"门锁反馈戳与计时戳须同窗（差 {gap}s）"
    assert abs(timer["window_gap_s"] - gap) < 0.01 or timer["window_gap_s"] <= 5.0

    conn = f10.raw_conn()
    try:
        rows = f10.formal_timers_for(conn, happy["box_code"])
        assert len(rows) == 1, "甲路径成功必须恰好落一行正式计时"
        row = rows[0]
        assert row["timer_code"] == happy["timer_code"]
        assert row["door_receipt_no"] == happy["receipt_no"]
        assert row["door_lock_ts"] == timer["door_lock_ts"]
        assert row["timer_ts"] == timer["timer_ts"]
        assert row["status"] == "计时中"
        # 箱门计时锁争用面已登记持有者（锁服务与写路径同事务）
        holders = f10.lock_rows_for(conn, "箱门计时锁")
        assert any(h["lock_name"] == f"箱门计时锁:{happy['box_code']}" for h in holders)
        won = f10.trace_outcomes(conn, "箱门计时锁")
        assert any(t["outcome"] == "won" for t in won)
        # 当班日志有正式启动记录
        j = conn.execute(
            "SELECT * FROM event_journal WHERE verb='door.timer.start' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert j is not None and happy["box_code"] in j["subject"]
    finally:
        conn.close()


def test_stale_lock_receipt_outside_window_rejected(client, auth, accident):
    """门锁回执时间戳超出同窗窗口 → 拒写且正式区不增行（防旧回执顶替）。"""
    box = accident["locked_happy"]
    f10.provision_box(
        client,
        auth,
        {k: box[k] for k in ("box_code", "box_name", "shift_code", "lane")},
        locked=1,
        receipt_no="DOOR-RCP-癸-02-STALE",
    )
    conn = f10.raw_conn()
    try:
        # 把回执与箱门当前反馈回拨到 2 小时前，制造非同窗
        conn.execute(
            "UPDATE door_lock_receipts SET lock_ts=? WHERE receipt_no=?",
            ("2026-01-01T00:00:00+00:00", "DOOR-RCP-癸-02-STALE"),
        )
        conn.execute(
            "UPDATE setting_boxes SET lock_ts=? WHERE box_code=?",
            ("2026-01-01T00:00:00+00:00", box["box_code"]),
        )
        conn.commit()
    finally:
        conn.close()

    r = client.post(
        f"/api/setting/boxes/{box['box_code']}/timers",
        headers=auth,
        json={"target_minutes": 30, "receipt_no": "DOOR-RCP-癸-02-STALE"},
    )
    assert r.status_code == 400
    assert "同窗" in r.json()["detail"] or "窗口" in r.json()["detail"]

    conn = f10.raw_conn()
    try:
        assert f10.table_count(conn, "hold_timers", "box_code=?", (box["box_code"],)) == 0
    finally:
        conn.close()


def test_single_write_path_no_shadow_timer_track(client):
    """择定甲路径后禁止乙路径双轨：库中不得出现影子计时表，meta 声明唯一写路径。"""
    meta = client.get("/api/meta")
    assert meta.status_code == 200
    f10meta = meta.json().get("f10") or {}
    assert f10meta.get("ticket") == "silkreel-10"
    assert f10meta.get("write_path") in ("甲", "A")

    conn = f10.raw_conn()
    try:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "hold_timers" in tables  # 正式计时栏（甲的唯一正式区）
        assert not any("shadow" in t and "timer" in t for t in tables), (
            "禁止乙路径影子计时匣双轨并行"
        )
        assert "shadow_hold_timers" not in tables
    finally:
        conn.close()


def test_viewer_and_anonymous_cannot_start_timer(client, auth):
    """席位口令仍走现行包：只读巡台写被拒（现行 actor_from 映射 401+只读口径），匿名 401。"""
    viewer = f10.login(client, "viewer", "silk-demo")
    box = {"box_code": "DX-癸-AUTH", "box_name": "权限箱", "shift_code": "癸班", "lane": ""}
    f10.provision_box(client, auth, box, locked=1, receipt_no="DOOR-RCP-AUTH-1")

    r = client.post(
        f"/api/setting/boxes/{box['box_code']}/timers",
        headers=viewer,
        json={"target_minutes": 10},
    )
    assert r.status_code in (401, 403), r.text
    assert "只读" in r.json()["detail"] or r.status_code == 403

    r_anon = client.post(
        f"/api/setting/boxes/{box['box_code']}/timers",
        json={"target_minutes": 10},
    )
    assert r_anon.status_code == 401
    assert "未登录" in r_anon.json()["detail"]

    conn = f10.raw_conn()
    try:
        assert f10.table_count(conn, "hold_timers", "box_code=?", (box["box_code"],)) == 0
    finally:
        conn.close()


def test_complete_timer_releases_door_timer_lock(client, auth, accident):
    """计时完成 → 正式行置已完成并释放箱门计时锁，下一轮可凭新回执再开。"""
    happy = accident["locked_happy"]
    box_code = "DX-癸-03"
    f10.provision_box(
        client,
        auth,
        {"box_code": box_code, "box_name": "完成箱", "shift_code": "癸班", "lane": ""},
        locked=1,
        receipt_no="DOOR-RCP-癸-03-1",
    )
    r = client.post(
        f"/api/setting/boxes/{box_code}/timers",
        headers=auth,
        json={"timer_code": "TIMER-癸-DONE", "target_minutes": 5},
    )
    assert r.status_code == 200, r.text
    tid = r.json()["id"]

    done = client.post(f"/api/timers/{tid}/complete", headers=auth, json={"note": "保温到时"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "已完成"

    conn = f10.raw_conn()
    try:
        holders = f10.lock_rows_for(conn, "箱门计时锁")
        assert not any(h["lock_name"] == f"箱门计时锁:{box_code}" for h in holders), (
            "计时完成后必须释放箱门计时锁"
        )
        row = f10.formal_timers_for(conn, box_code)[0]
        assert row["status"] == "已完成" and row["completed_at"]
    finally:
        conn.close()

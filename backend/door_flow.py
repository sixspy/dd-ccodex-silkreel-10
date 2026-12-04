"""silkreel-10 · 定型箱门服务。

职责：定型箱台账、门锁回执流水、门闸核验口径。
铁律（独核句）：箱门锁反馈与计时戳同窗，未锁禁开；癸班只认门锁回执。

本服务只做门态事实与核验，不写正式计时行；正式计时写入在 timer_flow 的
同一事务内调用 verify_gate，保证甲路径「核验 + 写入 + 校验」同事务。
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any

from backend import door_mutex, store
from backend.policy import PolicyError

TICKET = "silkreel-10"
CHAIN = "定型箱门未锁禁启动保温计时"
SHIFT_CODE = "癸班"
# 门锁反馈戳与计时戳允许的同窗上限（秒）。正常上报后立即启动，差距为毫秒级。
DOOR_LOCK_WINDOW_SECONDS = 1800


def _now_iso(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


def f10_meta() -> dict[str, Any]:
    """供 /api/meta 与测试断言：唯一写路径声明（甲），禁止乙路径双轨。"""
    return {
        "ticket": TICKET,
        "chain": CHAIN,
        "shift_code": SHIFT_CODE,
        "write_path": "甲",
        "path_id": "A",
        "write_path_detail": "箱门闭锁核验与正式计时写入与校验同事务，失败正式区不增行",
        "lock_surface": door_mutex.SURFACE,
        "window_seconds": DOOR_LOCK_WINDOW_SECONDS,
        "no_shadow_track": True,
        "pages": ["setting.html", "timer.html", "index.html", "drying.html", "login.html"],
    }


# ---------------------------------------------------------------------------
# 台账与回执
# ---------------------------------------------------------------------------

def register_box(
    conn,
    *,
    box_code: str,
    box_name: str = "",
    shift_code: str = SHIFT_CODE,
    lane: str = "",
    actor: str = "",
) -> dict:
    now = _now_iso()
    conn.execute(
        """
        INSERT INTO setting_boxes(
            box_code, box_name, shift_code, lane, door_locked,
            lock_receipt_no, lock_ts, lock_actor, updated_at)
        VALUES (?,?,?,?,0,'','','',?)
        ON CONFLICT(box_code) DO UPDATE SET
            box_name=excluded.box_name,
            shift_code=excluded.shift_code,
            lane=excluded.lane,
            updated_at=excluded.updated_at
        """,
        (box_code, box_name or box_code, shift_code or SHIFT_CODE, lane, now),
    )
    store.write_journal(
        conn, actor or "system", "door.box.register", f"setting_box:{box_code}",
        {"box_code": box_code, "shift_code": shift_code},
    )
    conn.commit()
    return get_box(conn, box_code)


def get_box(conn, box_code: str) -> dict | None:
    return store.fetchone(conn, "SELECT * FROM setting_boxes WHERE box_code=?", (box_code,))


def get_receipt(conn, receipt_no: str) -> dict | None:
    return store.fetchone(
        conn, "SELECT * FROM door_lock_receipts WHERE receipt_no=?", (receipt_no,)
    )


def list_boxes(conn) -> list[dict]:
    return store.fetchall(conn, "SELECT * FROM setting_boxes ORDER BY id")


def report_feedback(
    conn,
    *,
    box_code: str,
    locked: bool,
    receipt_no: str | None = None,
    actor: str = "",
    source: str = "定型箱门锁回执",
    note: str = "",
    now: datetime | None = None,
) -> dict:
    """上报一次门锁反馈，落回执流水并刷新箱子当前门态。

    locked=False（未锁反馈）同样留回执，但门闸永远不会据此放行计时。
    """
    moment = now or datetime.now(timezone.utc)
    now_iso = _now_iso(moment)
    if not get_box(conn, box_code):
        register_box(conn, box_code=box_code, actor=actor)
    rcp_no = receipt_no or f"DOOR-RCP-{box_code}-{secrets.token_hex(4)}"
    conn.execute(
        """
        INSERT INTO door_lock_receipts(
            receipt_no, box_code, locked, source, actor, note, lock_ts, created_at)
        VALUES (?,?,?,?,?,?,?,?)
        """,
        (rcp_no, box_code, 1 if locked else 0, source, actor, note, now_iso, now_iso),
    )
    conn.execute(
        """
        UPDATE setting_boxes
           SET door_locked=?, lock_receipt_no=?, lock_ts=?, lock_actor=?, updated_at=?
         WHERE box_code=?
        """,
        (1 if locked else 0, rcp_no, now_iso, actor, now_iso, box_code),
    )
    store.write_journal(
        conn,
        actor or "system",
        "door.feedback",
        f"setting_box:{box_code}",
        {
            "receipt_no": rcp_no,
            "locked": bool(locked),
            "source": source,
            "note": note,
            "lock_ts": now_iso,
        },
    )
    conn.commit()
    return {"receipt": get_receipt(conn, rcp_no), "box": get_box(conn, box_code)}


# ---------------------------------------------------------------------------
# 门闸核验（供 timer_flow 在同一事务内调用）
# ---------------------------------------------------------------------------

def evaluate_gate(
    conn,
    box: dict | None,
    *,
    receipt_no: str | None = None,
    now: datetime | None = None,
    window_seconds: int = DOOR_LOCK_WINDOW_SECONDS,
) -> dict[str, Any]:
    """纯口径评估：返回 can_start / gate_tone / gate_text / receipt / gap_s。"""
    moment = now or datetime.now(timezone.utc)
    if box is None:
        return {
            "can_start": False,
            "gate_tone": "bad",
            "gate_text": f"定型箱未登记，禁止启动保温计时（{SHIFT_CODE}只认门锁回执）",
            "receipt": None,
            "gap_s": None,
        }

    current_rcp = box.get("lock_receipt_no") or ""
    effective_rcp = receipt_no or current_rcp
    if receipt_no and receipt_no != current_rcp:
        return {
            "can_start": False,
            "gate_tone": "bad",
            "gate_text": (
                f"指定门锁回执 {receipt_no} 与定型箱当前闭锁反馈 {current_rcp or '无'} "
                f"不一致，禁止启动保温计时"
            ),
            "receipt": None,
            "gap_s": None,
        }

    if not box.get("door_locked") or not effective_rcp:
        return {
            "can_start": False,
            "gate_tone": "bad",
            "gate_text": (
                f"定型箱门未锁：无有效门锁回执，{CHAIN}；{SHIFT_CODE}只认门锁回执，"
                f"保温计时一律拒写"
            ),
            "receipt": None,
            "gap_s": None,
        }

    receipt = get_receipt(conn, effective_rcp)
    if receipt is None or not receipt.get("locked"):
        return {
            "can_start": False,
            "gate_tone": "bad",
            "gate_text": f"门锁回执 {effective_rcp} 非闭锁到位反馈：箱门未锁，禁启动保温计时",
            "receipt": receipt,
            "gap_s": None,
        }

    try:
        lock_ts = datetime.fromisoformat(receipt["lock_ts"])
        gap_s = (moment - lock_ts).total_seconds()
    except (KeyError, ValueError):
        gap_s = None

    if gap_s is None or gap_s < -60 or gap_s > window_seconds:
        return {
            "can_start": False,
            "gate_tone": "bad",
            "gate_text": (
                f"门锁反馈戳与计时戳超出同窗窗口（{window_seconds}s）或时间无效，"
                f"请重新闭锁上报门锁回执后再启动"
            ),
            "receipt": receipt,
            "gap_s": gap_s,
        }

    return {
        "can_start": True,
        "gate_tone": "ok",
        "gate_text": (
            f"箱门已闭锁，门锁回执 {receipt['receipt_no']} 与计时戳同窗"
            f"（相差 {gap_s:.2f}s），可启动保温计时"
        ),
        "receipt": receipt,
        "gap_s": round(gap_s, 3),
    }


def verify_gate(
    conn,
    box_code: str,
    *,
    receipt_no: str | None = None,
    now: datetime | None = None,
    window_seconds: int = DOOR_LOCK_WINDOW_SECONDS,
) -> dict[str, Any]:
    """事务内强制核验：不通过即抛 PolicyError（→ 400），调用方回滚正式写入。"""
    box = get_box(conn, box_code)
    gate = evaluate_gate(
        conn,
        box,
        receipt_no=receipt_no,
        now=now,
        window_seconds=window_seconds,
    )
    if not gate["can_start"]:
        raise PolicyError(gate["gate_text"])
    return gate


def door_board(conn, *, now: datetime | None = None) -> dict[str, Any]:
    """定型页 / 总览页共用的门态看板（页面只渲染此口径，不得自行臆造绿态）。"""
    moment = now or datetime.now(timezone.utc)
    boxes = list_boxes(conn)
    out_boxes = []
    for box in boxes:
        gate = evaluate_gate(conn, box, now=moment)
        item = dict(box)
        item["receipt"] = gate["receipt"]
        item["can_start"] = gate["can_start"]
        item["gate_tone"] = gate["gate_tone"]
        item["gate_text"] = gate["gate_text"]
        item["window_gap_s"] = gate["gap_s"]
        out_boxes.append(item)
    locked = sum(1 for b in out_boxes if b["door_locked"])
    ready = sum(1 for b in out_boxes if b["can_start"])
    return {
        "ticket": TICKET,
        "chain": CHAIN,
        "shift_code": SHIFT_CODE,
        "lock_surface": door_mutex.SURFACE,
        "window_seconds": DOOR_LOCK_WINDOW_SECONDS,
        "boxes": out_boxes,
        "total": len(out_boxes),
        "door_locked_count": locked,
        "ready_count": ready,
    }

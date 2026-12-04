"""silkreel-10 · 保温计时服务（甲路径 · 唯一写路径）。

甲路径契约：箱门闭锁核验（door_flow.verify_gate）与正式计时写入（hold_timers）
与校验（单号唯一 / 活动计时唯一 / 箱门计时锁主张）在**同一事务**内完成；
任一步失败 → rollback，正式区 hold_timers 不增行。

明确不实现乙路径：没有影子计时匣、没有「升正」迁移，禁止双轨并行。
"""
from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime, timezone
from typing import Any

from backend import door_flow, door_mutex, store
from backend.policy import PolicyError


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

def list_timers(
    conn,
    *,
    box_code: str | None = None,
    status: str | None = None,
    limit: int = 200,
) -> list[dict]:
    sql = "SELECT * FROM hold_timers WHERE 1=1"
    args: list[Any] = []
    if box_code:
        sql += " AND box_code=?"
        args.append(box_code)
    if status:
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    return store.fetchall(conn, sql, tuple(args))


def get_timer(conn, timer_id: int) -> dict | None:
    return store.fetchone(conn, "SELECT * FROM hold_timers WHERE id=?", (timer_id,))


def get_timer_by_code(conn, timer_code: str) -> dict | None:
    return store.fetchone(conn, "SELECT * FROM hold_timers WHERE timer_code=?", (timer_code,))


def timer_board(conn) -> dict:
    rows = list_timers(conn, limit=500)
    active = [r for r in rows if r["status"] == "计时中"]
    done = [r for r in rows if r["status"] == "已完成"]
    aborted = [r for r in rows if r["status"] == "已中止"]
    return {
        "total": len(rows),
        "active": len(active),
        "completed": len(done),
        "aborted": len(aborted),
        "active_rows": active[:20],
        "recent": rows[:20],
    }


# ---------------------------------------------------------------------------
# 甲路径唯一写口
# ---------------------------------------------------------------------------

def start_hold_timer(
    conn: sqlite3.Connection,
    *,
    box_code: str,
    actor: str,
    target_minutes: int = 30,
    timer_code: str | None = None,
    receipt_no: str | None = None,
    batch_ref: str = "",
    note: str = "",
    request_id: str | None = None,
    now: datetime | None = None,
) -> dict:
    """同事务门闸核验 + 箱门计时锁主张 + 正式计时写入。

    成功返回正式计时行；未锁/回执失效抛 PolicyError（400）；
    争用落败抛 door_mutex.DoorTimerLockBusy（API 映射 409）。
    """
    moment = now or _now()
    request_id = request_id or secrets.token_hex(8)
    if not isinstance(target_minutes, int) or isinstance(target_minutes, bool) or target_minutes <= 0:
        raise PolicyError("保温时长须为正整数分钟")
    if target_minutes > 600:
        raise PolicyError("保温时长超出上限 600 分钟")

    code = timer_code or (
        f"TIMER-{box_code}-{moment.strftime('%Y%m%d%H%M%S')}-{request_id[:6]}"
    )

    # 显式立即写事务：把核验、锁、写入、校验钉在同一个 DB 事务窗口。
    try:
        conn.execute("BEGIN IMMEDIATE")
        owns_transaction = True
    except sqlite3.OperationalError:
        # 调用方已开启事务时沿用其事务（测试/复用场景）。
        owns_transaction = False

    timer_id: int | None = None
    try:
        # 1) 门闸核验：箱门当前反馈 + 门锁回执 + 同窗窗口（读在事务内）
        gate = door_flow.verify_gate(
            conn, box_code, receipt_no=receipt_no, now=moment
        )
        receipt = gate["receipt"]

        # 2) 争用面「箱门计时锁」原子主张（同事务；落败即抛）
        lock = door_mutex.claim(
            conn,
            box_code,
            actor=actor or "unknown",
            request_id=request_id,
            now=moment,
            ttl_seconds=max(1800, int(target_minutes) * 60 + 600),
        )

        # 3) 业务校验：单号唯一、同箱不得有活动正式计时
        if get_timer_by_code(conn, code) is not None:
            raise PolicyError(f"计时单号 {code} 已存在，禁止重复落正式行")
        active = store.fetchone(
            conn,
            "SELECT id, timer_code FROM hold_timers WHERE box_code=? AND status='计时中'",
            (box_code,),
        )
        if active is not None:
            raise door_mutex.DoorTimerLockBusy(
                f"定型箱 {box_code} 已有计时中的正式保温计时 "
                f"{active['timer_code']}；争用面「{door_mutex.SURFACE}」双开被拒"
            )

        # 4) 正式区写入：门锁戳与计时戳同行同窗落库
        cur = conn.execute(
            """
            INSERT INTO hold_timers(
                timer_code, box_code, shift_code, batch_ref, target_minutes, status,
                door_receipt_no, door_lock_ts, timer_ts, window_gap_s,
                operator, note, created_at, completed_at, completed_note)
            VALUES (?,?,?,?,?, '计时中', ?, ?, ?, ?, ?, ?, ?, '', '')
            """,
            (
                code,
                box_code,
                door_flow.SHIFT_CODE,
                batch_ref or "",
                int(target_minutes),
                receipt["receipt_no"],
                receipt["lock_ts"],
                moment.isoformat(),
                float(gate["gap_s"] or 0.0),
                actor or "unknown",
                note or "",
                moment.isoformat(),
            ),
        )
        timer_id = int(cur.lastrowid)

        store.write_journal(
            conn,
            actor or "unknown",
            "door.timer.start",
            f"setting_box:{box_code}",
            {
                "hold_timer_id": timer_id,
                "timer_code": code,
                "box_code": box_code,
                "batch_ref": batch_ref,
                "target_minutes": target_minutes,
                "door_receipt_no": receipt["receipt_no"],
                "door_lock_ts": receipt["lock_ts"],
                "timer_ts": moment.isoformat(),
                "window_gap_s": gate["gap_s"],
                "lock_name": lock["lock_name"],
                "lock_generation": lock["generation"],
                "path": "甲",
            },
        )
        if owns_transaction:
            conn.commit()
    except door_mutex.DoorTimerLockBusy:
        if owns_transaction:
            conn.rollback()
        # 落败痕迹独立补记（正式区与主事务均已回滚，不产生计时行）
        door_mutex.record_loss(
            conn, box_code, actor=actor or "unknown", request_id=request_id,
            reason="door-timer-lock-busy",
        )
        raise
    except PolicyError as exc:
        if owns_transaction:
            conn.rollback()
        _record_reject(
            conn,
            actor=actor or "unknown",
            box_code=box_code,
            timer_code=code,
            reason=str(exc),
        )
        raise
    except sqlite3.IntegrityError as exc:
        # 部分唯一索引 ux_hold_timers_active_box 的并发兜底
        if owns_transaction:
            conn.rollback()
        door_mutex.record_loss(
            conn, box_code, actor=actor or "unknown", request_id=request_id,
            reason=f"integrity:{exc}",
        )
        raise door_mutex.DoorTimerLockBusy(
            f"箱门计时锁并发写入冲突，双开被拒：{exc}"
        ) from exc

    return get_timer(conn, timer_id)


def _record_reject(
    conn: sqlite3.Connection, *, actor: str, box_code: str, timer_code: str, reason: str
) -> None:
    """拒写留当班日志（独立事务）；正式计时区保证无行。"""
    store.write_journal(
        conn,
        actor,
        "door.timer.reject",
        f"setting_box:{box_code}",
        {
            "box_code": box_code,
            "timer_code": timer_code,
            "reason": reason,
            "chain": door_flow.CHAIN,
            "shift": door_flow.SHIFT_CODE,
        },
    )
    conn.commit()


# ---------------------------------------------------------------------------
# 完结 / 中止（释放箱门计时锁）
# ---------------------------------------------------------------------------

def _finish(conn, timer_id: int, actor: str, status: str, note: str) -> dict:
    row = get_timer(conn, timer_id)
    if row is None:
        raise LookupError("保温计时单不存在")
    if row["status"] != "计时中":
        raise PolicyError(f"计时单 {row['timer_code']} 已处于「{row['status']}」，不能重复操作")
    now_iso = _now().isoformat()
    conn.execute(
        "UPDATE hold_timers SET status=?, completed_at=?, completed_note=? WHERE id=?",
        (status, now_iso, note or "", timer_id),
    )
    door_mutex.release(conn, row["box_code"], actor=actor)
    store.write_journal(
        conn,
        actor or "unknown",
        f"door.timer.{ 'complete' if status == '已完成' else 'abort'}",
        f"hold_timer:{timer_id}",
        {"timer_code": row["timer_code"], "box_code": row["box_code"], "note": note},
    )
    conn.commit()
    return get_timer(conn, timer_id)


def complete_timer(conn, timer_id: int, actor: str, note: str = "") -> dict:
    return _finish(conn, timer_id, actor, "已完成", note)


def abort_timer(conn, timer_id: int, actor: str, note: str = "") -> dict:
    return _finish(conn, timer_id, actor, "已中止", note)

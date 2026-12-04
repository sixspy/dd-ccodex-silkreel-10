"""silkreel-10 · 争用面「箱门计时锁」。

与通用 backend.mutex 不同，本服务的 claim/release 参与调用方的单一写事务
（不自行 commit），使「门闸核验 + 锁主张 + 正式计时写入」处于同一事务；
落败痕迹由 record_loss 在回滚后以独立事务补记，保证争用可观测。

锁名按定型箱展开为 ``箱门计时锁:{box_code}``，争用面的 canonical 名仍是
「箱门计时锁」，/api/mutex 与测试均按此前缀识别。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from backend import store

SURFACE = "箱门计时锁"
DEFAULT_TTL_SECONDS = 2400


class DoorTimerLockBusy(Exception):
    """箱门计时锁已被另一并发启动持有：双成必须被拒。"""


def lock_name_for(box_code: str) -> str:
    return f"{SURFACE}:{box_code}"


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def claim(
    conn: sqlite3.Connection,
    box_code: str,
    *,
    actor: str,
    request_id: str,
    now: datetime | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> dict:
    """在调用方事务内原子主张箱门计时锁；落败抛 DoorTimerLockBusy。

    成功同时写一条 mutex_traces(outcome='won')，随主事务一起提交。
    """
    now = now or datetime.now(timezone.utc)
    name = lock_name_for(box_code)
    holder = f"{actor}#{request_id}"
    expires_at = _iso(now + timedelta(seconds=ttl_seconds))
    now_iso = _iso(now)

    held = store.fetchone(conn, "SELECT * FROM mutex_holders WHERE lock_name=?", (name,))
    if held is not None:
        live = True
        exp = held.get("expires_at") or ""
        if exp:
            try:
                live = datetime.fromisoformat(exp) > now
            except ValueError:
                live = True
        if live:
            raise DoorTimerLockBusy(
                f"争用面「{SURFACE}」已被 {held['holder']} 持有"
                f"（generation={held['generation']}）：同一定型箱并发启动只许一成，"
                f"箱门计时锁双开被拒"
            )
        generation = int(held["generation"]) + 1
        conn.execute(
            "UPDATE mutex_holders SET holder=?, generation=?, expires_at=? WHERE lock_name=?",
            (holder, generation, expires_at, name),
        )
    else:
        generation = 1
        try:
            conn.execute(
                "INSERT INTO mutex_holders(lock_name, holder, generation, expires_at) "
                "VALUES (?,?,?,?)",
                (name, holder, generation, expires_at),
            )
        except sqlite3.IntegrityError as exc:  # 并发抢先插入的兜底
            raise DoorTimerLockBusy(
                f"争用面「{SURFACE}」并发主张冲突：箱门计时锁双开被拒"
            ) from exc

    conn.execute(
        "INSERT INTO mutex_traces(lock_name, actor, outcome, created_at) "
        "VALUES (?,?,?,?)",
        (name, actor, "won", now_iso),
    )
    return {
        "lock_name": name,
        "holder": holder,
        "generation": generation,
        "expires_at": expires_at,
    }


def record_loss(
    conn: sqlite3.Connection,
    box_code: str,
    *,
    actor: str,
    request_id: str,
    reason: str = "lock-busy",
) -> None:
    """主事务回滚后调用：以独立事务补记 lost 痕迹（落败可审计）。"""
    name = lock_name_for(box_code)
    conn.execute(
        "INSERT INTO mutex_traces(lock_name, actor, outcome, created_at) VALUES (?,?,?,?)",
        (name, actor, "lost", datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()


def release(conn: sqlite3.Connection, box_code: str, *, actor: str = "") -> None:
    """在计时完结事务内释放锁并留 released 痕迹（随主事务提交）。"""
    name = lock_name_for(box_code)
    conn.execute("DELETE FROM mutex_holders WHERE lock_name=?", (name,))
    conn.execute(
        "INSERT INTO mutex_traces(lock_name, actor, outcome, created_at) VALUES (?,?,?,?)",
        (name, actor or "system", "released", datetime.now(timezone.utc).isoformat()),
    )


def list_door_locks(conn: sqlite3.Connection) -> list[dict]:
    return store.fetchall(
        conn,
        "SELECT * FROM mutex_holders WHERE lock_name LIKE ? ORDER BY id",
        (f"{SURFACE}%",),
    )

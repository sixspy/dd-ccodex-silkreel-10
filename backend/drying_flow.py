"""silkreel-10 · 烘丝页服务（烘丝 → 定型 上游交接口径）。

烘丝房台账为只读展示口径；定型门闸/计时的唯一写路径在 door_flow + timer_flow，
本服务不另开计时写口，避免双轨。
"""
from __future__ import annotations

from datetime import datetime, timezone

from backend import store

SEED_ROOMS: list[dict] = [
    {
        "room_code": "HR-烘-甲",
        "room_name": "烘丝甲房",
        "shift_code": "癸班",
        "temp_c": 68.5,
        "humidity_pct": 52.0,
        "status": "烘丝中",
        "batch_ref": "卷-癸-03",
    },
    {
        "room_code": "HR-烘-乙",
        "room_name": "烘丝乙房",
        "shift_code": "癸班",
        "temp_c": 72.0,
        "humidity_pct": 48.0,
        "status": "烘丝中",
        "batch_ref": "卷-癸-05",
    },
    {
        "room_code": "HR-烘-丙",
        "room_name": "烘丝丙房",
        "shift_code": "癸班",
        "temp_c": 61.0,
        "humidity_pct": 60.0,
        "status": "已烘待定型",
        "batch_ref": "卷-癸-06",
    },
]


def ensure(conn) -> None:
    now = datetime.now(timezone.utc).isoformat()
    for room in SEED_ROOMS:
        conn.execute(
            """
            INSERT OR IGNORE INTO drying_rooms(
                room_code, room_name, shift_code, temp_c, humidity_pct,
                status, batch_ref, updated_at)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            (
                room["room_code"],
                room["room_name"],
                room["shift_code"],
                room["temp_c"],
                room["humidity_pct"],
                room["status"],
                room["batch_ref"],
                now,
            ),
        )
    conn.commit()


def list_rooms(conn) -> list[dict]:
    ensure(conn)
    return store.fetchall(conn, "SELECT * FROM drying_rooms ORDER BY id")


def room_board(conn) -> dict:
    rooms = list_rooms(conn)
    running = sum(1 for r in rooms if r["status"] == "烘丝中")
    waiting = sum(1 for r in rooms if r["status"] == "已烘待定型")
    return {"rooms": rooms, "running": running, "waiting_setting": waiting}

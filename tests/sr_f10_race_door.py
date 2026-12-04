"""sr_f10 · 争用失败测：争用面「箱门计时锁」双成必须红。

两个并发请求同时对同一已锁定型箱发起保温计时：
- 正确实现：箱门计时锁 + 单事务 + 正式区活动行唯一约束 → 恰好一成一败，
  正式区恰一行，mutex_traces 留下 won/lost；
- 缺陷表现（本测以断言钉死）：双成——两个请求都 200、正式区两行——即事故复现，
  测试必须红。

HTTP 双请求的端到端形态由仓库根目录脚本 race_sr_f10_door.py 对活服务执行；
本文件在服务边界用真实线程 + 每线程独立 SQLite 连接复现同一争用。
"""
from __future__ import annotations

import threading
from pathlib import Path

import pytest

import _f10_support as f10

ROOT = f10.ROOT
SURFACE = "箱门计时锁"


def _seed_locked_race_box(db_path: Path, box_code: str, receipt_no: str) -> None:
    from backend import door_flow, store

    conn = store.bootstrap(db_path)
    try:
        door_flow.register_box(
            conn,
            box_code=box_code,
            box_name=f"争用箱-{box_code}",
            shift_code="癸班",
            lane="定型争用列",
        )
        door_flow.report_feedback(
            conn,
            box_code=box_code,
            locked=True,
            receipt_no=receipt_no,
            actor="gui-race",
            source="定型箱门锁回执",
            note="争用夹具：门已锁",
        )
    finally:
        conn.close()


def _fire_dual_start(db_path: Path, box_code: str, rounds: int = 1):
    """返回 (outcomes, ) ；每个 round 两个线程并发发起同一箱的计时。"""
    from backend import timer_flow

    outcomes: list[tuple[str, str, str]] = []
    results_lock = threading.Lock()

    def worker(round_no: int, idx: int, barrier: threading.Barrier) -> None:
        conn = None
        try:
            conn = f10.raw_conn(str(db_path))
            barrier.wait(timeout=10)
            timer = timer_flow.start_hold_timer(
                conn,
                box_code=box_code,
                actor="reeler",
                target_minutes=30,
                request_id=f"r{round_no}-w{idx}",
            )
            with results_lock:
                outcomes.append(("ok", str(timer["id"]), timer["timer_code"]))
        except Exception as exc:  # 争用落败必须是领域拒写，而不是裸崩
            with results_lock:
                outcomes.append(("err", type(exc).__name__, str(exc)))
        finally:
            if conn is not None:
                conn.close()

    threads = []
    for round_no in range(rounds):
        barrier = threading.Barrier(2)
        for idx in range(2):
            t = threading.Thread(target=worker, args=(round_no, idx, barrier))
            threads.append(t)
        for t in threads[-2:]:
            t.start()
    for t in threads:
        t.join(timeout=30)
    return outcomes


@pytest.mark.parametrize("round_no", [1, 2, 3])
def test_dual_concurrent_start_single_winner_no_double_success(tmp_path, round_no):
    """三轮并发双请求：每轮同一箱恰好一成一败；双成即红。"""
    db_path = tmp_path / f"race_f10_{round_no}.db"
    box_code = f"DX-癸-RACE-{round_no}"
    _seed_locked_race_box(db_path, box_code, f"DOOR-RCP-RACE-{round_no}")

    outcomes = _fire_dual_start(db_path, box_code)
    assert len(outcomes) == 2, f"应有两个并发结果，实际 {outcomes}"

    oks = [o for o in outcomes if o[0] == "ok"]
    errs = [o for o in outcomes if o[0] == "err"]

    # 核心独核：箱门计时锁双成必须红 → 这里断言绝不能双成
    assert len(oks) == 1, (
        f"争用面「{SURFACE}」出现双成（两个并发启动都成功）！outcomes={outcomes}"
    )
    assert len(errs) == 1, f"落败方必须被锁/事务拒写，实际 outcomes={outcomes}"
    err_type, err_msg = errs[0][1], errs[0][2]
    assert "箱门计时锁" in err_msg or "锁" in err_msg, (
        f"落败原因必须指向箱门计时锁争用，实际 {err_type}: {err_msg}"
    )

    conn = f10.raw_conn(str(db_path))
    try:
        rows = f10.formal_timers_for(conn, box_code)
        assert len(rows) == 1, f"正式区必须恰一行，双成会留下两行：{rows}"
        assert rows[0]["status"] == "计时中"
        assert rows[0]["door_receipt_no"] == f"DOOR-RCP-RACE-{round_no}"

        holders = f10.lock_rows_for(conn, SURFACE)
        assert len(holders) == 1, f"箱门计时锁持有者应唯一：{holders}"
        assert holders[0]["lock_name"] == f"{SURFACE}:{box_code}"

        traces = f10.trace_outcomes(conn, SURFACE)
        outcomes_seen = {t["outcome"] for t in traces}
        assert "won" in outcomes_seen, f"必须记录 won 痕迹：{traces}"
        assert "lost" in outcomes_seen, f"必须记录 lost 痕迹：{traces}"
    finally:
        conn.close()


def test_race_script_exists_with_concurrent_dual_request_contract():
    """仓库根必须有并发双请求脚本 race_sr_f10_door（禁止跳过）。"""
    script = ROOT / "race_sr_f10_door.py"
    assert script.is_file(), "缺少并发双请求脚本 race_sr_f10_door.py"
    text = script.read_text(encoding="utf-8")
    assert "Thread" in text or "asyncio" in text or "concurrent.futures" in text
    assert "Barrier" in text or "barrier" in text or "gather" in text
    assert "/timers" in text and "door-feedback" in text
    assert "箱门计时锁" in text or "race" in text.lower()
    # 脚本必须以不变量判定退出码，而不是只发请求
    assert "sys.exit" in text or "raise SystemExit" in text

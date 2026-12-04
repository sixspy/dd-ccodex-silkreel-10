#!/usr/bin/env python3
"""silkreel-10 · 并发双请求脚本：争用面「箱门计时锁」。

用法（先起服务，例如）：
    SILKREEL_DB=/tmp/sr_f10_race.db .venv/bin/python -m uvicorn app:app \
        --host 127.0.0.1 --port 13340
    .venv/bin/python race_sr_f10_door.py

脚本两段：
  1) 事故复现：夹具态「箱门未锁却开保温计时」→ 必须 400 拒写且正式区零行；
  2) 争用双请求：同一已锁箱，Barrier 对齐后两个线程同时 POST 启动保温计时 →
     必须恰好一成一败（409/400），正式区恰一行，箱门计时锁唯一持有者，
     mutex_traces 留下 won/lost。
任一不变量被破坏（双成 / 未锁落行）即以退出码 1 报红。
仅用标准库，便于在任意 Python 3 环境直跑。
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

SURFACE = "箱门计时锁"


def log(msg: str) -> None:
    print(f"[race_sr_f10_door] {msg}", flush=True)


def http_json(base: str, method: str, path: str, token: str | None = None,
              payload: dict | None = None, timeout: float = 15.0):
    parts = urllib.parse.urlsplit(path)
    enc_path = urllib.parse.quote(parts.path, safe="/")
    url = base.rstrip("/") + enc_path
    if parts.query:
        url += "?" + parts.query
    data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8")
            return resp.status, (json.loads(text) if text else None)
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(text)
        except json.JSONDecodeError:
            return e.code, {"detail": text}
    except urllib.error.URLError as e:
        return 0, {"detail": f"连接失败 {url}: {e.reason}"}


def login(base: str, user: str, password: str) -> str:
    status, body = http_json(base, "POST", "/api/login",
                             payload={"login_name": user, "password": password})
    if status != 200 or not body.get("token"):
        raise SystemExit(f"登录失败 status={status} body={body}")
    return body["token"]


def register_and_feedback(base, token, box_code, box_name, locked, receipt_no, note=""):
    st, body = http_json(base, "POST", "/api/setting/boxes", token, {
        "box_code": box_code, "box_name": box_name, "shift_code": "癸班", "lane": "定型争用列"})
    if st != 200:
        raise SystemExit(f"登记定型箱失败 {box_code}: {st} {body}")
    st, body = http_json(base, "POST", f"/api/setting/boxes/{box_code}/door-feedback", token, {
        "locked": locked, "receipt_no": receipt_no,
        "source": "定型箱门锁回执", "note": note})
    if st != 200:
        raise SystemExit(f"门锁回执上报失败 {receipt_no}: {st} {body}")
    return body


def list_timers(base, token, box_code):
    st, body = http_json(base, "GET", f"/api/timers?box_code={urllib.parse.quote(box_code)}", token)
    if st != 200:
        raise SystemExit(f"查询计时列表失败: {st} {body}")
    return body


def phase_accident(base, token, stamp) -> list[str]:
    """夹具「箱门未锁却开保温计时」复现：必须拒写、正式区不增行。"""
    failures: list[str] = []
    box = f"DX-癸-ACC-{stamp}"
    rcp = f"DOOR-RCP-ACC-{stamp}-U"
    register_and_feedback(base, token, box, "事故复现箱", False, rcp,
                          note="夹具：箱门未锁却开保温计时")
    st, body = http_json(base, "POST", f"/api/setting/boxes/{box}/timers", token, {
        "timer_code": f"TIMER-ACC-{stamp}", "target_minutes": 30,
        "batch_ref": "卷-癸-07", "note": "事故复现"})
    log(f"事故复现（未锁启动）→ HTTP {st} detail={body.get('detail') if isinstance(body, dict) else body}")
    if st != 400 or "未锁" not in str(body.get("detail", "")):
        failures.append(f"未锁启动应 400 且明细含「未锁」，实际 {st} {body}")
    rows = list_timers(base, token, box)
    if rows:
        failures.append(f"未锁拒写后正式区仍有 {len(rows)} 行：{rows}（甲路径边界被破坏）")
    else:
        log("事故复现成立且被拦：正式计时区零增行")
    return failures


def phase_race(base, token, stamp) -> list[str]:
    """同一已锁箱并发双请求：箱门计时锁必须裁决一成一败。"""
    failures: list[str] = []
    box = f"DX-癸-RACE-{stamp}"
    rcp = f"DOOR-RCP-RACE-{stamp}-L"
    register_and_feedback(base, token, box, "争用双请求箱", True, rcp,
                         note="争用夹具：门已闭锁")

    results: list[tuple[int, dict]] = []
    results_lock = threading.Lock()
    barrier = threading.Barrier(2)

    def dual_request(idx: int) -> None:
        barrier.wait(timeout=10)  # 对齐到同一刻发出
        st, body = http_json(base, "POST", f"/api/setting/boxes/{box}/timers", token, {
            "target_minutes": 30, "batch_ref": f"卷-race-{idx}",
            "note": f"并发双请求 #{idx + 1}"})
        with results_lock:
            results.append((st, body))
        log(f"并发请求 #{idx + 1} → HTTP {st} "
            f"timer_id={body.get('id') if isinstance(body, dict) else '?'} "
            f"detail={body.get('detail') if isinstance(body, dict) and st != 200 else ''}")

    threads = [threading.Thread(target=dual_request, args=(i,), name=f"race-{i+1}")
               for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    if len(results) != 2:
        failures.append(f"并发请求结果数异常：{len(results)}")
        return failures

    wins = [r for r in results if 200 <= r[0] < 300]
    losses = [r for r in results if r[0] in (400, 409)]
    log(f"双请求结果：成功 {len(wins)} / 被拒 {len(losses)}（状态 {[r[0] for r in results]}）")

    if len(wins) != 1:
        failures.append(f"箱门计时锁双成！成功数={len(wins)}，results={results}（争用失败测应红）")
    if len(losses) != 1:
        failures.append(f"落败方应为 400/409，实际 results={results}")
    if losses and "箱门计时锁" not in str(losses[0][1].get("detail", "")) and "锁" not in str(losses[0][1].get("detail", "")):
        failures.append(f"落败明细须指向箱门计时锁，实际 {losses[0][1]}")

    rows = list_timers(base, token, box)
    active = [r for r in rows if r.get("status") == "计时中"]
    if len(rows) != 1 or len(active) != 1:
        failures.append(f"正式区应恰 1 行计时中，实际 rows={rows}")
    else:
        row = rows[0]
        if row.get("door_receipt_no") != rcp:
            failures.append(f"正式行未绑定同窗门锁回执 {rcp}：{row}")
        else:
            log(f"正式区唯一计时行 {row['timer_code']} 绑定回执 {rcp}，"
                f"双戳窗口差 {row.get('window_gap_s')}s")

    st, mutex_state = http_json(base, "GET", "/api/mutex", token)
    if st == 200:
        holders = [h for h in mutex_state.get("holders", [])
                   if h.get("lock_name", "").startswith(SURFACE + ":") and box in h["lock_name"]]
        traces = [t for t in mutex_state.get("traces", [])
                  if t.get("lock_name", "").startswith(SURFACE + ":") and box in t["lock_name"]]
        outcomes = {t.get("outcome") for t in traces}
        log(f"锁持有者 {[(h['lock_name'], h['holder'], h['generation']) for h in holders]}；"
            f"痕迹 outcomes={sorted(outcomes)}")
        if len(holders) != 1:
            failures.append(f"箱门计时锁持有者应唯一，实际 {holders}")
        if "won" not in outcomes or "lost" not in outcomes:
            failures.append(f"mutex_traces 须含 won/lost，实际 {outcomes}")
    else:
        failures.append(f"/api/mutex 查询失败 {st} {mutex_state}")

    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="silkreel-10 箱门计时锁并发双请求脚本")
    parser.add_argument("--base-url", default="http://127.0.0.1:13340")
    parser.add_argument("--user", default="reeler")
    parser.add_argument("--password", default="silk-demo")
    args = parser.parse_args()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + f"-{time.time_ns() % 100000:05d}"
    log(f"目标服务 {args.base_url}；班次 癸班；编号 silkreel-10；写路径=甲（单事务）")
    token = login(args.base_url, args.user, args.password)
    log("席位口令登录成功（仍走现行 /api/login 令牌包）")

    failures = []
    failures += phase_accident(args.base_url, token, stamp)
    failures += phase_race(args.base_url, token, stamp)

    if failures:
        log("=" * 60)
        for f in failures:
            log("RED · " + f)
        log(f"结论：{len(failures)} 项不变量失败（箱门计时锁双成/未锁落行即事故）")
        return 1
    log("=" * 60)
    log("GREEN · 未锁拒写零增行；并发双请求一成一败；箱门计时锁唯一；正式区恰一行")
    return 0


if __name__ == "__main__":
    sys.exit(main())

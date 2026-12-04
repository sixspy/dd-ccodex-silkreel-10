"""sr_f10 · 乙相页证：定型页不得把「未锁」刷成「可开」假绿。

虽然写路径择定甲（单事务），前端仍须只认服务端门态：
- 定型页 /setting.html 必须有门闸挂载点与真值契约（拉 /api/setting/doors）；
- app.js 的门闸渲染必须由 door_locked/can_start 决定红/绿，
  未锁一律 red/bad 且禁用启动按钮，禁止硬编码「可开」假绿；
- 五个在册页面（定型页、计时页、总览页、烘丝页、登录页）必须全部可达且导航互通；
- 未锁夹具的门态接口本身必须返回 can_start=False / tone=bad（页面假绿的根因在口径）。

本文件先于实现编写，首次运行必须全红。
"""
from __future__ import annotations

import re

import pytest

import _f10_support as f10

ROOT = f10.ROOT


@pytest.fixture()
def accident():
    return f10.load_accident_fixture()


def _get_text(client, path: str) -> str:
    r = client.get(path)
    assert r.status_code == 200, f"GET {path} -> {r.status_code}: {r.text[:200]}"
    return r.text


# ---------------------------------------------------------------------------
# 五页在册、可达、导航互通
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "path,page_marker,title_fragment",
    [
        ("/setting.html", 'data-page="setting"', "定型"),
        ("/timer.html", 'data-page="timer"', "计时"),
        ("/index.html", 'data-page="dashboard"', "总览"),
        ("/drying.html", 'data-page="drying"', "烘丝"),
        ("/login.html", 'data-page="login"', "登录"),
    ],
)
def test_five_pages_present_and_marked(client, path, page_marker, title_fragment):
    html = _get_text(client, path)
    assert page_marker in html, f"{path} 缺少 {page_marker}"
    assert title_fragment in html


def test_five_pages_navigate_to_f10_pages(client):
    """业务页导航必须把 定型/计时/烘丝 三页串起来（登录页除外）。"""
    for path in ("/index.html", "/setting.html", "/timer.html", "/drying.html"):
        html = _get_text(client, path)
        assert 'href="/setting.html"' in html, f"{path} 缺定型页导航"
        assert 'href="/timer.html"' in html, f"{path} 缺计时页导航"
        assert 'href="/drying.html"' in html, f"{path} 缺烘丝页导航"


def test_root_serves_login_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert 'data-page="login"' in r.text
    assert 'name="login_name"' in r.text and 'name="password"' in r.text


# ---------------------------------------------------------------------------
# 定型页：真值门闸，未锁不得假绿
# ---------------------------------------------------------------------------

def test_setting_page_has_gate_mounts_and_truth_contract(client):
    html = _get_text(client, "/setting.html")
    # 门态看板、横幅、启动按钮、反馈表单挂载点
    for marker in (
        'id="door-board"',
        'id="gate-banner"',
        'id="start-timer-btn"',
        'id="door-feedback-form"',
        'id="timer-start-form"',
        '/api/setting/doors',
    ):
        assert marker in html, f"定型页缺少门闸契约标记 {marker}"
    # 页面文案必须把禁令说死，而不是给出无条件「可开」
    assert "未锁" in html and "禁" in html


def test_appjs_setting_gate_paints_unlocked_red_and_disables_button(client):
    js = _get_text(client, "/assets/app.js")
    # 定型页渲染器存在并注册
    assert "settingPage" in js
    assert re.search(r"page\s*===\s*[\"']setting[\"']", js), "app.js 未注册 setting 页"
    # 必须消费服务端真值字段
    assert "/api/setting/doors" in js
    assert "can_start" in js or "door_locked" in js
    # 未锁分支必须落 red/bad 文案与禁用
    assert "gate-bad" in js or "gate.bad" in js or '"bad"' in js or "'bad'" in js
    assert "未锁" in js
    assert "禁启动" in js or "禁止启动" in js or "禁开" in js
    assert "disabled" in js
    # 反向守卫：不得存在把未锁/门态直接刷成绿色可开的硬编码
    # （允许绿色仅出现在 can_start/door_locked 为真的分支）
    assert not re.search(
        r"(door_locked|can_start)\s*[?]?\s*(true|1)\s*[:=].{0,40}?(gate-ok|green|可开)",
        js,
    ), "发现无条件/反向假绿渲染"
    assert "假绿" in js or "truth" in js.lower() or "真值" in js, (
        "门闸渲染应留下真值守卫标记（注释/标识），防止回退成假绿"
    )


def test_css_provides_distinct_red_and_green_gate_tones(client):
    css = _get_text(client, "/assets/app.css")
    assert ".gate.bad" in css and ".gate.ok" in css
    # 红相必须是警示红系
    bad_block = css.split(".gate.bad", 1)[1][:200]
    assert "#fde8ea" in bad_block or "var(--warn)" in bad_block or "#9c3d42" in bad_block


# ---------------------------------------------------------------------------
# 门态接口口径：未锁夹具返回红态不可开（页面不假绿的数据源保证）
# ---------------------------------------------------------------------------

def test_door_board_reports_unlocked_fixture_as_red_not_green(client, auth, accident):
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

    r = client.get("/api/setting/doors", headers=auth)
    assert r.status_code == 200, r.text
    board = r.json()
    assert board.get("ticket") == "silkreel-10"
    assert board.get("lock_surface") == "箱门计时锁"
    target = next(b for b in board["boxes"] if b["box_code"] == box["box_code"])
    assert target["door_locked"] == 0
    assert target["can_start"] is False, "未锁箱门态必须 can_start=False"
    assert target["gate_tone"] in ("bad", "red"), f"未锁必须红态，实际 {target['gate_tone']}"
    assert "未锁" in target["gate_text"]

    # 同一口径下启动必被拒（页面按钮即便被绕过，服务端也拦）
    r2 = client.post(
        f"/api/setting/boxes/{box['box_code']}/timers",
        headers=auth,
        json=accident["timer_attempt"],
    )
    assert r2.status_code == 400
    assert "未锁" in r2.json()["detail"]


def test_door_board_reports_locked_fixture_as_green(client, auth, accident):
    happy = accident["locked_happy"]
    f10.provision_box(
        client,
        auth,
        {k: happy[k] for k in ("box_code", "box_name", "shift_code", "lane")},
        locked=1,
        receipt_no=happy["receipt_no"],
    )
    r = client.get("/api/setting/doors", headers=auth)
    target = next(b for b in r.json()["boxes"] if b["box_code"] == happy["box_code"])
    assert target["door_locked"] == 1
    assert target["can_start"] is True
    assert target["gate_tone"] == "ok"
    assert happy["receipt_no"] in target["gate_text"] or happy["receipt_no"] in target.get(
        "lock_receipt_no", ""
    )


# ---------------------------------------------------------------------------
# 计时页与总览页消费正式区
# ---------------------------------------------------------------------------

def test_timer_page_and_api_list_formal_rows(client, auth, accident):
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
        json={"timer_code": "TIMER-页证-01", "target_minutes": 15},
    )
    assert r.status_code == 200, r.text

    page = _get_text(client, "/timer.html")
    assert 'id="timer-list"' in page
    assert "/api/timers" in page or "timerPage" in _get_text(client, "/assets/app.js")

    rows = client.get("/api/timers", headers=auth).json()
    assert any(t["timer_code"] == "TIMER-页证-01" and t["status"] == "计时中" for t in rows)


def test_overview_dashboard_includes_f10_door_and_timer_section(client, auth):
    r = client.get("/api/dashboard", headers=auth)
    assert r.status_code == 200, r.text
    dash = r.json()
    assert "setting" in dash, "工序总览服务必须汇总定型箱门闸"
    assert "timers" in dash, "工序总览服务必须汇总保温计时"
    assert "drying" in dash, "总览须含烘丝页口径"
    html = _get_text(client, "/index.html")
    assert 'id="f10-door"' in html or "f10-door" in html
    js = _get_text(client, "/assets/app.js")
    assert "f10-door" in js and "setting" in js

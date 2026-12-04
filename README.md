# silkreel · 缫丝煮茧纤度封存与丝绞发运台

所属领域：**其它垂类** · 子方向：缫丝·煮茧纤度封存与丝绞发运

## 技术栈

- FastAPI + Vue 3（CDN 静态多页）+ SQLite
- 单服务 Docker，页面与 API 同端口 **13340**
- 环境变量 `SILKREEL_DB`（默认 `/data/silkreel.db`）

## 一键起栈

```bash
docker compose up -d --build
```

浏览器打开 http://localhost:13340/

## 本机开发

```bash
pip install -r requirements.txt
set SILKREEL_DB=data/silkreel.db
uvicorn app:app --reload --port 13340
pytest -q
```

## 账号

| 工号 | 口令 | 角色 |
|------|------|------|
| reeler | silk-demo | 缫丝工（可写） |
| viewer | silk-demo | 巡台（只读） |

## 主链路

茧批分拣锁定 → 煮茧场次 → 纤度曲线封存 → 落丝筒管 → 抱合/切断检 → 丝绞入库 → 出库扣绞余长

不变量：未锁定茧批禁止开煮茧；未封存纤度曲线禁止正式抱合检出证；无合格正式检禁止出库扣余长；
**定型箱门未锁禁止启动保温计时（silkreel-10 · 癸班，甲路径单事务，只认门锁回执）**。

外置纤度仪（`denier_stub`）与煮茧槽温（`bath_stub`）为空桩，须在「外设空桩」页联机后方可开场或纤度仪写点。

## silkreel-10 · 癸班定型箱门计时闸

当班事故：**定型箱门未锁却启动保温计时**。主链路定为「定型箱门未锁禁启动保温计时」。
写路径择定**甲路径且唯一**：`backend/door_flow.py`（定型箱门服务：箱台账、门锁回执、同窗门闸核验）
与 `backend/timer_flow.py`（保温计时服务）在**同一事务**内完成
门闸核验 → 争用面「箱门计时锁」主张（`backend/door_mutex.py`）→ 正式区 `hold_timers`
写入与校验；任一步失败即回滚，**正式区不增行**。乙未影子计时匣 / 升正迁入双轨明确不实现。

独核句：**箱门锁反馈与计时戳同窗，未锁禁开；癸班只认门锁回执。**

- 五页在册且导航互通：`frontend/setting.html`（定型页，真值门闸：未锁渲染红态并禁用启动按钮，绝不假绿）、
  `frontend/timer.html`（计时页台账/完结）、`frontend/index.html`（总览页 f10 门闸与计时看板）、
  `frontend/drying.html`（烘丝页）、`frontend/login.html`（登录页，口令仍走现行 `/api/login` 令牌包）。
- 主要 API：`POST /api/setting/boxes`、`GET /api/setting/doors`、
  `POST /api/setting/boxes/{box_code}/door-feedback`、
  `POST /api/setting/boxes/{box_code}/timers`（门服务 + 计时服务联调写口，每请求独立连接）、
  `GET /api/timers`、`POST /api/timers/{id}/complete|abort`、`GET /api/drying/rooms`。
- 争用裁决：锁名 `箱门计时锁:{box_code}`（复用 `mutex_holders`/`mutex_traces`，落 won/lost/released 痕迹），
  另有部分唯一索引 `ux_hold_timers_active_box`（同箱至多一条「计时中」正式行）作落库兜底；并发双请求恰好一成一败（200/409）。
- 先红后绿测试（`pytest.ini` 已收录 `sr_f10_*.py`）：
  - `tests/sr_f10_door_timer.py`：甲路径落库边界——未锁拒写且 `hold_timers` 零增行、双戳同窗、单写路径、权限、完结释放锁；
  - `tests/sr_f10_mirage_timer.py`：定型页/JS/CSS 不得把未锁刷成可开假绿、五页可达、门态接口红/绿口径；
  - `tests/sr_f10_race_door.py`：真实线程 + 每线程独立 SQLite 连接的并发双启动，断言「箱门计时锁双成必须红」。
- 事故夹具：`fixtures/sr_f10_door_unlocked.json`（夹具名「箱门未锁却开保温计时」）。
- 并发双请求脚本：起服务后执行 `python race_sr_f10_door.py`（纯标准库；先复现未锁事故，再 Barrier 对齐双请求争用裁决；不变量破坏退出码 1）。
- 红/绿证据留存于 `f10_evidence/`（`red_phase.log`、`green_phase.log`、`race_script_run.log`、DOM 冒烟日志）。
/* silkreel 前端：丝绸米白 + 胭脂粉步骤条 */
(function () {
  const TOKEN_KEY = "silkreel_token";
  const USER_KEY = "silkreel_user";

  function token() {
    return localStorage.getItem(TOKEN_KEY) || "";
  }

  function authHeaders() {
    const t = token();
    return t ? { Authorization: "Bearer " + t } : {};
  }

  function saveSession(data) {
    localStorage.setItem(TOKEN_KEY, data.token);
    localStorage.setItem(USER_KEY, JSON.stringify(data.user || {}));
  }

  function clearSession() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    window.location.href = "/login.html";
  }

  function requireAuth() {
    if (!token()) {
      window.location.href = "/login.html";
      return false;
    }
    return true;
  }

  async function api(path, options) {
    const opts = Object.assign({ headers: {} }, options || {});
    opts.headers = Object.assign({}, authHeaders(), opts.headers || {});
    if (opts.body && typeof opts.body === "object" && !(opts.body instanceof FormData)) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    const res = await fetch(path, opts);
    const text = await res.text();
    let data;
    try {
      data = text ? JSON.parse(text) : null;
    } catch (e) {
      data = { detail: text || res.statusText };
    }
    if (!res.ok) {
      const msg = (data && data.detail) || res.statusText;
      throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    return data;
  }

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        if (k === "className") node.className = attrs[k];
        else if (k === "text") node.textContent = attrs[k];
        else if (k.startsWith("on") && typeof attrs[k] === "function") {
          node.addEventListener(k.slice(2).toLowerCase(), attrs[k]);
        } else node.setAttribute(k, attrs[k]);
      });
    }
    (children || []).forEach((c) => {
      if (typeof c === "string") node.appendChild(document.createTextNode(c));
      else if (c) node.appendChild(c);
    });
    return node;
  }

  function flash(container, message, kind) {
    if (!container) return;
    container.innerHTML = "";
    container.appendChild(el("div", { className: "flash " + (kind || "err"), text: message }));
  }

  function renderTable(columns, rows) {
    const table = el("table", { className: "data" });
    const thead = el("thead");
    const hr = el("tr");
    columns.forEach((c) => hr.appendChild(el("th", { text: c.label })));
    thead.appendChild(hr);
    table.appendChild(thead);
    const tbody = el("tbody");
    rows.forEach((row) => {
      const tr = el("tr");
      columns.forEach((c) => {
        const val = typeof c.render === "function" ? c.render(row) : row[c.key];
        tr.appendChild(el("td", { text: val == null ? "" : String(val) }));
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    return table;
  }

  function paintUserBar() {
    const bar = document.getElementById("userbar");
    if (!bar) return;
    let user = {};
    try {
      user = JSON.parse(localStorage.getItem(USER_KEY) || "{}");
    } catch (e) {
      user = {};
    }
    bar.textContent = user.display ? user.display + "（" + user.role_code + "）" : "";
    const logout = document.getElementById("logout-btn");
    if (logout) logout.addEventListener("click", clearSession);
  }

  function paintStepbar(steps, counts) {
    const host = document.getElementById("stepbar");
    if (!host || !steps) return;
    host.innerHTML = "";
    steps.forEach((s, i) => {
      const cnt = counts && counts[i] != null ? counts[i] : 0;
      const done = cnt > 0;
      host.appendChild(
        el("div", { className: "step" + (done ? " done" : "") }, [
          el("strong", { text: s.label }),
          el("span", { text: s.hint + " · " + cnt }),
        ])
      );
    });
  }

  async function loadMetaStepbar() {
    try {
      const meta = await api("/api/meta");
      const dash = await api("/api/dashboard");
      const counts = (dash.pipeline || []).map((p) => p.count);
      paintStepbar(meta.process_steps, counts);
    } catch (e) {
      /* 首页可忽略 */
    }
  }

  async function loginPage() {
    const form = document.getElementById("login-form");
    const err = document.getElementById("login-err");
    if (!form) return;
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const fd = new FormData(form);
      try {
        const data = await api("/api/login", {
          method: "POST",
          body: {
            login_name: fd.get("login_name"),
            password: fd.get("password"),
          },
        });
        saveSession(data);
        window.location.href = "/index.html";
      } catch (e) {
        flash(err, e.message, "err");
      }
    });
  }

  async function dashboardPage() {
    if (!requireAuth()) return;
    paintUserBar();
    const err = document.getElementById("dash-err");
    const kpi = document.getElementById("kpi-grid");
    const pipe = document.getElementById("pipeline-list");
    try {
      const data = await api("/api/dashboard");
      const meta = await api("/api/meta");
      paintStepbar(
        meta.process_steps,
        (data.pipeline || []).map((p) => p.count)
      );
      if (kpi) {
        kpi.innerHTML = "";
        const items = [
          ["锁定茧批", data.cocoon.locked],
          ["在煮场次", data.cook.open],
          ["封存曲线", data.denier.sealed],
          ["落丝筒管", data.bobbin.count],
          ["正式合格检", data.cohesion.formal_ok],
          ["在库丝绞", data.skein.in_stock],
        ];
        items.forEach(([label, num]) => {
          kpi.appendChild(
            el("div", { className: "kpi" }, [
              el("div", { className: "num", text: String(num) }),
              el("div", { className: "muted", text: label }),
            ])
          );
        });
      }
      if (pipe) {
        pipe.innerHTML = "";
        (data.pipeline || []).forEach((p) => {
          pipe.appendChild(
            el("div", { className: "card" }, [
              el("h3", { text: p.label + " · " + p.count }),
              el("p", { className: "muted", text: p.hint }),
            ])
          );
        });
      }
      paintF10Dashboard(data);
    } catch (e) {
      flash(err, e.message, "err");
    }
  }

  async function cocoonPage() {
    if (!requireAuth()) return;
    paintUserBar();
    loadMetaStepbar();
    const list = document.getElementById("batch-list");
    const err = document.getElementById("page-err");
    const form = document.getElementById("batch-form");
    async function reload() {
      try {
        const rows = await api("/api/batches");
        if (list) {
          list.innerHTML = "";
          list.appendChild(
            renderTable(
              [
                { key: "batch_code", label: "批号" },
                { key: "sort_grade", label: "分级" },
                { key: "net_kg", label: "净重kg" },
                {
                  key: "locked",
                  label: "锁定",
                  render: (r) => (r.locked ? "已锁" : "未锁"),
                },
              ],
              rows
            )
          );
        }
      } catch (e) {
        flash(err, e.message, "err");
      }
    }
    if (form) {
      form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(form);
        try {
          await api("/api/batches", {
            method: "POST",
            body: {
              batch_code: fd.get("batch_code"),
              origin_hall: fd.get("origin_hall"),
              gross_kg: parseFloat(fd.get("gross_kg")),
              net_kg: parseFloat(fd.get("net_kg")),
              note: fd.get("note") || "",
            },
          });
          form.reset();
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }
    const lockForm = document.getElementById("lock-form");
    if (lockForm) {
      lockForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const id = parseInt(new FormData(lockForm).get("batch_id"), 10);
        try {
          await api("/api/batches/" + id + "/lock", { method: "POST" });
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }
    reload();
  }

  async function cookPage() {
    if (!requireAuth()) return;
    paintUserBar();
    loadMetaStepbar();
    const err = document.getElementById("page-err");
    const list = document.getElementById("cook-list");
    const form = document.getElementById("cook-form");
    async function reload() {
      try {
        const rows = await api("/api/cook-sessions");
        if (list) {
          list.innerHTML = "";
          list.appendChild(
            renderTable(
              [
                { key: "session_code", label: "场次" },
                { key: "batch_code", label: "茧批" },
                { key: "bath_lane", label: "槽列" },
                {
                  key: "closed",
                  label: "状态",
                  render: (r) => (r.closed ? "已收锅" : "煮茧中"),
                },
              ],
              rows
            )
          );
        }
      } catch (e) {
        flash(err, e.message, "err");
      }
    }
    if (form) {
      form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(form);
        try {
          await api("/api/cook-sessions", {
            method: "POST",
            body: {
              session_code: fd.get("session_code"),
              batch_id: parseInt(fd.get("batch_id"), 10),
              bath_lane: fd.get("bath_lane"),
              target_cycles: parseInt(fd.get("target_cycles") || "3", 10),
              note: fd.get("note") || "",
            },
          });
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }
    reload();
  }

  async function denierPage() {
    if (!requireAuth()) return;
    paintUserBar();
    loadMetaStepbar();
    const err = document.getElementById("page-err");
    const list = document.getElementById("curve-list");
    async function reload() {
      try {
        const rows = await api("/api/curves");
        if (list) {
          list.innerHTML = "";
          list.appendChild(
            renderTable(
              [
                { key: "curve_code", label: "曲线号" },
                { key: "avg_denier", label: "均纤" },
                { key: "cv_pct", label: "不匀%" },
                {
                  key: "sealed",
                  label: "封存",
                  render: (r) => (r.sealed ? "已封存" : "草稿"),
                },
              ],
              rows
            )
          );
        }
      } catch (e) {
        flash(err, e.message, "err");
      }
    }
    const form = document.getElementById("curve-form");
    if (form) {
      form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(form);
        try {
          await api("/api/curves", {
            method: "POST",
            body: {
              curve_code: fd.get("curve_code"),
              session_id: parseInt(fd.get("session_id"), 10),
              spindle_lane: fd.get("spindle_lane"),
              as_shadow: fd.get("as_shadow") === "1",
            },
          });
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }
    reload();
  }

  async function skeinPage() {
    if (!requireAuth()) return;
    paintUserBar();
    loadMetaStepbar();
    const err = document.getElementById("page-err");
    const lots = document.getElementById("lot-list");
    const ships = document.getElementById("ship-list");
    async function reload() {
      try {
        const lotRows = await api("/api/skein-lots");
        const shipRows = await api("/api/ship-manifests");
        if (lots) {
          lots.innerHTML = "";
          lots.appendChild(
            renderTable(
              [
                { key: "lot_code", label: "丝绞号" },
                { key: "warehouse_slot", label: "库位" },
                { key: "remaining_m", label: "余长m" },
                { key: "status", label: "状态" },
              ],
              lotRows
            )
          );
        }
        if (ships) {
          ships.innerHTML = "";
          ships.appendChild(
            renderTable(
              [
                { key: "manifest_code", label: "运单" },
                { key: "ship_kg", label: "出库kg" },
                { key: "deducted_m", label: "扣余m" },
                { key: "remaining_m_after", label: "剩余m" },
              ],
              shipRows
            )
          );
        }
      } catch (e) {
        flash(err, e.message, "err");
      }
    }
    reload();
  }

  async function stubsPage() {
    if (!requireAuth()) return;
    paintUserBar();
    const err = document.getElementById("page-err");
    const denierBox = document.getElementById("denier-stub");
    const bathBox = document.getElementById("bath-stub");
    async function reload() {
      try {
        const d = await api("/api/stubs/denier");
        const b = await api("/api/stubs/bath");
        if (denierBox) {
          denierBox.textContent =
            "纤度仪：" + (d.linked ? "已联机" : "空桩") + "，末读 " + (d.last_denier ?? "—");
        }
        if (bathBox) {
          bathBox.textContent =
            "槽温探针：" + (b.linked ? "已联机" : "空桩") + "，末读 " + (b.last_temp_c ?? "—") + "℃";
        }
      } catch (e) {
        flash(err, e.message, "err");
      }
    }
    const dForm = document.getElementById("denier-stub-form");
    if (dForm) {
      dForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(dForm);
        try {
          await api("/api/stubs/denier", {
            method: "PATCH",
            body: {
              linked: fd.get("linked") === "1",
              last_denier: parseFloat(fd.get("last_denier")),
            },
          });
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }
    const bForm = document.getElementById("bath-stub-form");
    if (bForm) {
      bForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(bForm);
        try {
          await api("/api/stubs/bath", {
            method: "PATCH",
            body: {
              linked: fd.get("linked") === "1",
              last_temp_c: parseFloat(fd.get("last_temp_c")),
            },
          });
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }
    reload();
  }

  // ---------- silkreel-10 · 定型门闸真值渲染（未锁=红，禁止假绿） ----------
  // 真值守卫：门态颜色只来自服务端 /api/setting/doors 的 gate_tone/can_start，
  // 前端绝不把未锁箱刷成「可开」绿态（mirage 假绿回归由 sr_f10_mirage_timer 钉死）。
  function gateNode(box) {
    const tone = box && box.gate_tone === "ok" ? "ok" : "bad";
    const text = box ? box.gate_text || "" : "暂无定型箱门态回执";
    return el("div", { className: "gate " + tone, "data-gate-tone": tone }, [
      el("span", { className: "gate-dot" }),
      el("span", { className: "gate-text", text: text }),
    ]);
  }

  function timerColumns() {
    return [
      { key: "timer_code", label: "计时单号" },
      { key: "box_code", label: "定型箱" },
      { key: "shift_code", label: "班次" },
      { key: "door_receipt_no", label: "门锁回执" },
      { key: "door_lock_ts", label: "门锁反馈戳" },
      { key: "timer_ts", label: "计时戳" },
      {
        key: "window_gap_s",
        label: "同窗差s",
        render: (r) => (r.window_gap_s == null ? "" : Number(r.window_gap_s).toFixed(2)),
      },
      { key: "target_minutes", label: "时长分" },
      { key: "status", label: "状态" },
    ];
  }

  async function settingPage() {
    if (!requireAuth()) return;
    paintUserBar();
    const err = document.getElementById("page-err");
    const board = document.getElementById("door-board");
    const banner = document.getElementById("gate-banner");
    const btn = document.getElementById("start-timer-btn");
    const startForm = document.getElementById("timer-start-form");
    const fbForm = document.getElementById("door-feedback-form");
    const timerList = document.getElementById("timer-list");

    function currentBoxCode() {
      return (startForm && new FormData(startForm).get("box_code")) || "DX-癸-01";
    }

    function paintBanner(box) {
      if (!banner) return;
      banner.innerHTML = "";
      banner.appendChild(gateNode(box));
      const ready = !!(box && box.can_start && box.gate_tone === "ok");
      if (btn) {
        btn.disabled = !ready;
        btn.dataset.gateReady = ready ? "1" : "0";
        btn.textContent = ready ? "启动保温计时" : "箱门未锁 · 禁启动保温计时";
      }
    }

    async function reload() {
      try {
        const data = await api("/api/setting/doors");
        const boxes = data.boxes || [];
        if (board) {
          board.innerHTML = "";
          if (!boxes.length) {
            board.appendChild(el("p", { className: "muted", text: "尚未登记定型箱，请先在下方上报门锁反馈。" }));
          }
          boxes.forEach((b) => {
            const row = el("div", { className: "gate-row" }, [
              el("span", { className: "gate-code", text: b.box_code + "（" + (b.shift_code || "癸班") + "）" }),
              gateNode(b),
            ]);
            board.appendChild(row);
          });
        }
        const code = currentBoxCode();
        const cur = boxes.find((b) => b.box_code === code) || boxes[0] || null;
        paintBanner(cur);

        if (timerList) {
          timerList.innerHTML = "";
          const rows = await api("/api/timers?box_code=" + encodeURIComponent(code) + "&limit=20");
          if (!rows.length) {
            timerList.appendChild(el("p", { className: "muted", text: "该箱暂无正式计时行（未锁拒写不会落行）。" }));
          } else {
            timerList.appendChild(renderTable(timerColumns(), rows));
          }
        }
      } catch (e) {
        flash(err, e.message, "err");
      }
    }

    if (fbForm) {
      fbForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(fbForm);
        try {
          const body = {
            box_code: fd.get("box_code"),
            locked: fd.get("locked") === "1",
            note: fd.get("note") || "",
          };
          const rcp = (fd.get("receipt_no") || "").trim();
          if (rcp) body.receipt_no = rcp;
          const res = await api("/api/setting/boxes/" + encodeURIComponent(body.box_code) + "/door-feedback", {
            method: "POST",
            body,
          });
          flash(err, "门锁回执已上报：" + (res.receipt && res.receipt.receipt_no || ""), "ok");
          if (startForm) {
            const boxInput = startForm.querySelector('[name="box_code"]');
            if (boxInput) boxInput.value = body.box_code;
          }
          fbForm.reset();
          if (fbForm.querySelector('[name="box_code"]')) fbForm.querySelector('[name="box_code"]').value = body.box_code;
          if (fbForm.querySelector('[name="locked"]')) fbForm.querySelector('[name="locked"]').value = body.locked ? "1" : "0";
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }

    if (startForm) {
      startForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        if (btn && btn.disabled) {
          flash(err, "箱门未锁或回执非同窗有效：禁止启动保温计时（服务端同样拒写）", "err");
          return;
        }
        const fd = new FormData(startForm);
        const body = {
          box_code: fd.get("box_code"),
          target_minutes: parseInt(fd.get("target_minutes") || "30", 10),
          batch_ref: fd.get("batch_ref") || "",
          note: "",
        };
        const code = (fd.get("timer_code") || "").trim();
        const rcp = (fd.get("receipt_no") || "").trim();
        if (code) body.timer_code = code;
        if (rcp) body.receipt_no = rcp;
        try {
          const t = await api("/api/setting/boxes/" + encodeURIComponent(body.box_code) + "/timers", {
            method: "POST",
            body,
          });
          flash(err, "保温计时已正式落账：" + t.timer_code + "，门锁回执 " + t.door_receipt_no + "（双戳同窗）", "ok");
          startForm.reset();
          if (startForm.querySelector('[name="box_code"]')) startForm.querySelector('[name="box_code"]').value = body.box_code;
          if (startForm.querySelector('[name="target_minutes"]')) startForm.querySelector('[name="target_minutes"]').value = body.target_minutes;
          reload();
        } catch (e) {
          flash(err, e.message, "err");
          reload();
        }
      });
    }

    const boxInput2 = startForm && startForm.querySelector('[name="box_code"]');
    if (boxInput2) boxInput2.addEventListener("change", reload);
    reload();
  }

  async function timerPage() {
    if (!requireAuth()) return;
    paintUserBar();
    const err = document.getElementById("page-err");
    const list = document.getElementById("timer-list");
    const filterForm = document.getElementById("timer-filter-form");
    const finishForm = document.getElementById("timer-finish-form");

    async function reload() {
      try {
        const fd = filterForm ? new FormData(filterForm) : null;
        const params = new URLSearchParams();
        if (fd) {
          const bc = (fd.get("box_code") || "").trim();
          const st = fd.get("status") || "";
          if (bc) params.set("box_code", bc);
          if (st) params.set("status", st);
        }
        params.set("limit", "200");
        const rows = await api("/api/timers?" + params.toString());
        if (list) {
          list.innerHTML = "";
          if (!rows.length) {
            list.appendChild(el("p", { className: "muted", text: "暂无正式计时行。" }));
            return;
          }
          const table = renderTable(timerColumns(), rows);
          list.appendChild(table);
          const actionWrap = el("div", { className: "gate-board", style: "margin-top:10px;" });
          rows.filter((r) => r.status === "计时中").forEach((r) => {
            const row = el("div", { className: "gate-row" }, [
              el("span", { className: "gate-code", text: "#" + r.id + " " + r.timer_code + " · " + r.box_code }),
              (() => {
                const wrap = el("span");
                const doneBtn = el("button", {
                  className: "btn mini", type: "button", text: "完结",
                  onclick: async () => { await finishTimer(r.id, "完结计时"); },
                });
                const abortBtn = el("button", {
                  className: "btn mini ghost", type: "button", text: "中止",
                  style: "margin-left:8px;",
                  onclick: async () => { await finishTimer(r.id, "中止计时"); },
                });
                wrap.appendChild(doneBtn);
                wrap.appendChild(abortBtn);
                return wrap;
              })(),
            ]);
            actionWrap.appendChild(row);
          });
          if (actionWrap.children.length) list.appendChild(actionWrap);
        }
      } catch (e) {
        flash(err, e.message, "err");
      }
    }

    async function finishTimer(id, verb) {
      try {
        await api("/api/timers/" + id + (verb === "完结计时" ? "/complete" : "/abort"), {
          method: "POST", body: { note: "计时页操作：" + verb },
        });
        flash(err, "计时单 #" + id + " 已" + verb + "，箱门计时锁已释放", "ok");
        reload();
      } catch (e) {
        flash(err, e.message, "err");
      }
    }

    if (filterForm) {
      filterForm.addEventListener("submit", (ev) => { ev.preventDefault(); reload(); });
    }
    const refreshBtn = document.getElementById("timer-refresh-btn");
    if (refreshBtn) refreshBtn.addEventListener("click", reload);
    if (finishForm) {
      finishForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(finishForm);
        const id = parseInt(fd.get("timer_id"), 10);
        const action = ev.submitter && ev.submitter.value ? ev.submitter.value : "complete";
        if (!id) { flash(err, "请填写计时单 ID", "err"); return; }
        try {
          await api("/api/timers/" + id + (action === "abort" ? "/abort" : "/complete"), {
            method: "POST", body: { note: fd.get("note") || "" },
          });
          flash(err, "计时单 #" + id + " 已处理，箱门计时锁已释放", "ok");
          finishForm.reset();
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }
    reload();
  }

  async function dryingPage() {
    if (!requireAuth()) return;
    paintUserBar();
    const err = document.getElementById("page-err");
    const list = document.getElementById("drying-list");
    const gate = document.getElementById("drying-gate");
    try {
      const board = await api("/api/drying/rooms");
      if (list) {
        list.innerHTML = "";
        list.appendChild(renderTable([
          { key: "room_code", label: "烘丝房" },
          { key: "room_name", label: "名称" },
          { key: "shift_code", label: "班次" },
          { key: "temp_c", label: "温度℃" },
          { key: "humidity_pct", label: "湿度%" },
          { key: "batch_ref", label: "卷号" },
          { key: "status", label: "状态" },
        ], board.rooms || []));
      }
      if (gate) {
        gate.innerHTML = "";
        const doors = await api("/api/setting/doors");
        (doors.boxes || []).forEach((b) => gate.appendChild(el("div", { className: "gate-row" }, [
          el("span", { className: "gate-code", text: b.box_code }),
          gateNode(b),
        ])));
      }
    } catch (e) {
      flash(err, e.message, "err");
    }
  }

  function paintF10Dashboard(data) {
    const doorHost = document.getElementById("f10-door");
    const timerHost = document.getElementById("f10-timers");
    if (doorHost && data.setting) {
      doorHost.innerHTML = "";
      const board = data.setting;
      const summary = el("div", { className: "f10-summary" }, [
        el("span", { className: "chip", text: "定型箱 " + (board.total || 0) }),
        el("span", { className: "chip", text: "门已锁 " + (board.door_locked_count || 0) }),
        el("span", { className: "chip", text: "可启动 " + (board.ready_count || 0) }),
        el("span", { className: "chip", text: "争用面 " + (board.lock_surface || "箱门计时锁") }),
      ]);
      doorHost.appendChild(summary);
      (board.boxes || []).forEach((b) => {
        doorHost.appendChild(el("div", { className: "card", style: "margin-bottom:0;" }, [
          el("h3", { text: b.box_code + " · " + (b.box_name || b.shift_code || "癸班") }),
          gateNode(b),
        ]));
      });
    }
    if (timerHost && data.timers) {
      const tb = data.timers;
      timerHost.innerHTML = "";
      timerHost.appendChild(el("div", { className: "f10-summary" }, [
        el("span", { className: "chip", text: "计时中 " + (tb.active || 0) }),
        el("span", { className: "chip", text: "已完成 " + (tb.completed || 0) }),
        el("span", { className: "chip", text: "已中止 " + (tb.aborted || 0) }),
      ]));
      const rows = tb.active_rows || [];
      if (!rows.length) {
        timerHost.appendChild(el("p", { className: "muted", text: "当前无计时中的正式保温计时。" }));
      } else {
        timerHost.appendChild(renderTable(timerColumns(), rows));
      }
    }
  }

  function markNav() {
    const path = window.location.pathname.split("/").pop() || "";
    document.querySelectorAll(".hnav a").forEach((a) => {
      const href = a.getAttribute("href") || "";
      if (href.endsWith(path)) a.classList.add("active");
    });
  }

  const page = document.body && document.body.dataset.page;
  markNav();
  if (page === "login") loginPage();
  else if (page === "dashboard") dashboardPage();
  else if (page === "cocoon") cocoonPage();
  else if (page === "cook") cookPage();
  else if (page === "denier") denierPage();
  else if (page === "skein") skeinPage();
  else if (page === "stubs") stubsPage();
  else if (page === "setting") settingPage();
  else if (page === "timer") timerPage();
  else if (page === "drying") dryingPage();
})();
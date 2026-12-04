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

  // silkreel-08：支持单元格返回 DOM 节点的表格（操作按钮/徽标）。
  function renderNodeTable(columns, rows) {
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
        const td = el("td");
        const val = typeof c.render === "function" ? c.render(row) : row[c.key];
        if (val == null) {
          td.appendChild(document.createTextNode(""));
        } else if (typeof val === "string" || typeof val === "number") {
          td.textContent = String(val);
        } else {
          td.appendChild(val);
        }
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    return table;
  }

  // 徽标颜色一律由服务端 tone 驱动；block=未判级阻断红，绝不刷成可入假绿。
  const TONE_BADGE_CLASS = {
    block: "badge tone-block",
    warn: "badge tone-warn",
    ok: "badge tone-ok",
  };
  function toneBadge(tone, text) {
    const key = tone === "block" ? "block" : tone === "warn" ? "warn" : "ok";
    return el("span", { className: TONE_BADGE_CLASS[key], text: text });
  }

  function emptyRow(text) {
    return el("div", { className: "table-empty", text: text });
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
          ["已判黑板", data.board ? data.board.graded : 0],
          ["正式并丝", data.ply ? data.ply.counts.formal : 0],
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
      const f08 = document.getElementById("f08-guard");
      if (f08 && data.ply) {
        f08.innerHTML = "";
        const blocked = data.ply.counts.ungraded || 0;
        f08.appendChild(
          el("div", { className: "guard-banner " + (data.ply.all_clear ? "ok" : "block") }, [
            el("strong", {
              text: data.ply.all_clear
                ? "silkreel-08：黑板判级齐套，正式并丝闸口就绪。"
                : "silkreel-08 拦截：" + blocked + " 块黑板条干未判级（含辛班），只许影子并丝匣待排；总览绿灯不得代排并丝。",
            }),
            el("div", { className: "muted", style: "margin-top:4px;", text: data.ply.guard }),
            el("div", { style: "margin-top:8px;", }, [
              el("a", { href: "/board.html", text: "去黑板页判级落章 →" }),
              document.createTextNode("　"),
              el("a", { href: "/ply.html", text: "去并丝页影子待排/升正 →" }),
            ]),
          ])
        );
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

  async function boardPage() {
    if (!requireAuth()) return;
    paintUserBar();
    loadMetaStepbar();
    const err = document.getElementById("page-err");
    const list = document.getElementById("board-list");
    const form = document.getElementById("board-form");
    const gradeForm = document.getElementById("grade-form");

    function boardTone(r) {
      const graded = Number(r.graded) === 1 && r.grade && r.grade_token;
      if (!graded) return "block";
      return r.grade === "等外" ? "warn" : "ok";
    }
    function boardBadge(r) {
      const graded = Number(r.graded) === 1 && r.grade && r.grade_token;
      return toneBadge(boardTone(r), graded ? "已判级·" + r.grade + "·章已落" : "未判级·判级章未落");
    }

    async function sendToShadow(r) {
      try {
        await api("/api/ply-shadows", {
          method: "POST",
          body: {
            board_id: r.id,
            ply_spec: "2合1",
            scheduled_slot: (r.shift || "") + "-并丝台",
            note: "黑板页送影子匣",
          },
        });
        flash(err, "黑板 " + r.board_code + " 已送入影子并丝匣·影子待排", "ok");
      } catch (e) {
        flash(err, e.message, "err");
      }
    }

    async function reload() {
      try {
        const rows = await api("/api/board-grades");
        if (list) {
          list.innerHTML = "";
          if (!rows.length) {
            list.appendChild(emptyRow("暂无黑板条干记录；先登记辛班黑板（如 HB-辛-08）条干样。"));
            return;
          }
          list.appendChild(
            renderNodeTable(
              [
                { key: "board_code", label: "黑板号" },
                { key: "shift", label: "班次" },
                { key: "lane", label: "台列" },
                { key: "evenness_cv", label: "条干CV%" },
                {
                  label: "细节/粗节/棉结",
                  render: (r) => r.thin_places + " / " + r.thick_places + " / " + r.neps,
                },
                { label: "判级状态", render: (r) => boardBadge(r) },
                {
                  label: "操作",
                  render: (r) =>
                    el("button", {
                      className: "btn ghost",
                      type: "button",
                      onClick: () => sendToShadow(r),
                      text: "送影子并丝匣",
                    }),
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
          await api("/api/board-grades", {
            method: "POST",
            body: {
              board_code: fd.get("board_code"),
              shift: fd.get("shift"),
              lane: fd.get("lane") || "",
              evenness_cv: parseFloat(fd.get("evenness_cv") || "0"),
              thin_places: parseInt(fd.get("thin_places") || "0", 10),
              thick_places: parseInt(fd.get("thick_places") || "0", 10),
              neps: parseInt(fd.get("neps") || "0", 10),
              board_blocks: parseInt(fd.get("board_blocks") || "10", 10),
              note: fd.get("note") || "",
            },
          });
          form.reset();
          flash(err, "黑板条干已登记；当前为未判级，判级章落后方可升正并丝。", "ok");
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }

    if (gradeForm) {
      gradeForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(gradeForm);
        const id = parseInt(fd.get("board_id"), 10);
        try {
          await api("/api/board-grades/" + id + "/grade", {
            method: "POST",
            body: { grade: fd.get("grade") },
          });
          flash(err, "判级章已落，可到并丝页将影子项确认升正。", "ok");
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }

    reload();
  }

  async function plyPage() {
    if (!requireAuth()) return;
    paintUserBar();
    loadMetaStepbar();
    const err = document.getElementById("page-err");
    const guard = document.getElementById("ply-guard");
    const eligibility = document.getElementById("board-eligibility");
    const shadowList = document.getElementById("shadow-list");
    const formalList = document.getElementById("formal-list");
    const lockState = document.getElementById("lock-state");
    const shadowForm = document.getElementById("shadow-form");

    async function promote(shadow) {
      try {
        await api("/api/ply-shadows/" + shadow.id + "/promote", { method: "POST", body: {} });
        flash(err, "影子项 " + shadow.shadow_code + " 已经「判级并丝锁」原子升正正式并丝栏。", "ok");
        reload();
      } catch (e) {
        // 未判级升正会被服务端齐套闸拒绝（400），原文展示，页面不伪造可入。
        flash(err, e.message, "err");
        reload();
      }
    }

    async function reload() {
      try {
        const data = await api("/api/ply/board");

        if (guard) {
          guard.innerHTML = "";
          const blocked = data.counts.ungraded || 0;
          guard.appendChild(
            el("div", { className: "guard-banner " + (data.all_clear ? "ok" : "block") }, [
              el("strong", {
                text: data.all_clear
                  ? "判级齐套：当前黑板均已落判级章，影子项可确认升正。"
                  : "拦截：" + blocked + " 块黑板未判级（辛班 HB-辛-08 类）——只许影子待排，不得刷成可入假绿、不得借总览绿灯代排。",
              }),
              el("div", { className: "muted", style: "margin-top:4px;", text: data.guard }),
            ])
          );
        }

        if (eligibility) {
          eligibility.innerHTML = "";
          if (!data.board_view.length) {
            eligibility.appendChild(emptyRow("暂无黑板记录。"));
          } else {
            eligibility.appendChild(
              renderNodeTable(
                [
                  { key: "board_code", label: "黑板号" },
                  { key: "shift", label: "班次" },
                  { key: "evenness_cv", label: "条干CV%" },
                  { label: "判级状态", render: (r) => toneBadge(r.tone, r.badge) },
                  {
                    label: "正式可入判定",
                    render: (r) =>
                      r.can_formal_ply
                        ? toneBadge("ok", "可入·判级章落")
                        : toneBadge("block", "不可入·未判级"),
                  },
                  {
                    label: "影子状态",
                    render: (r) =>
                      r.shadow_status
                        ? el("span", {
                            className: "badge " + (r.shadow_status === "已升正" ? "tone-ok" : "tone-warn"),
                            text: r.shadow_status,
                          })
                        : el("span", { className: "muted", text: "未送匣" }),
                  },
                ],
                data.board_view
              )
            );
          }
        }

        if (shadowList) {
          shadowList.innerHTML = "";
          if (!data.shadows.length) {
            shadowList.appendChild(emptyRow("影子并丝匣为空：未判级并丝意图应先在此待排。"));
          } else {
            shadowList.appendChild(
              renderNodeTable(
                [
                  { key: "shadow_code", label: "影子号" },
                  { key: "board_code", label: "黑板" },
                  { key: "ply_spec", label: "规格" },
                  { key: "scheduled_slot", label: "台位" },
                  {
                    label: "暂存口径",
                    render: (r) =>
                      el("span", {
                        className: "badge " + (Number(r.board_graded) === 1 ? "tone-ok" : "tone-block"),
                        text: r.reason,
                      }),
                  },
                  {
                    label: "状态",
                    render: (r) =>
                      el("span", {
                        className:
                          "badge " + (r.status === "已升正" ? "tone-ok" : r.status === "影子待排" ? "tone-warn" : ""),
                        text: r.status,
                      }),
                  },
                  {
                    label: "操作",
                    render: (r) =>
                      r.status === "影子待排"
                        ? el("button", { className: "btn", type: "button", onClick: () => promote(r), text: "确认升正" })
                        : el("span", { className: "muted", text: "已升正 #" + (r.formal_plan_id || "") }),
                  },
                ],
                data.shadows
              )
            );
          }
        }

        if (formalList) {
          formalList.innerHTML = "";
          if (!data.formal.length) {
            formalList.appendChild(emptyRow("正式并丝栏为空：判级齐套后经锁原子升正才会增行。"));
          } else {
            formalList.appendChild(
              renderNodeTable(
                [
                  { key: "plan_code", label: "正式计划号" },
                  { key: "board_code", label: "黑板" },
                  { key: "grade_snapshot", label: "等级快照" },
                  { key: "ply_spec", label: "规格" },
                  { key: "scheduled_slot", label: "台位" },
                  {
                    label: "落库闸口",
                    render: (r) =>
                      r.violation
                        ? el("span", { className: "badge incident", text: "事故·未判级误入" })
                        : toneBadge("ok", "齐套闸通过"),
                  },
                ],
                data.formal
              )
            );
          }
        }

        if (lockState) {
          lockState.innerHTML = "";
          try {
            const mx = await api("/api/mutex");
            const holders = (mx.holders || []).filter((h) => h.lock_name === data.lock_name);
            const traces = (mx.traces || [])
              .filter((t) => t.lock_name === data.lock_name)
              .slice(0, 8);
            if (!holders.length) {
              lockState.appendChild(el("div", { text: "锁「" + data.lock_name + "」当前无持锁人（临界区瞬时持有、用完即释）。" }));
            }
            holders.forEach((h) => {
              lockState.appendChild(
                el("div", { style: "margin:4px 0;" }, [
                  el("span", { className: "badge lock", text: "持锁：" + h.holder + " · gen=" + h.generation }),
                ])
              );
            });
            if (traces.length) {
              const line = el("div", { style: "margin-top:6px;" });
              line.appendChild(el("strong", { text: "近期争用痕迹：" }));
              line.appendChild(document.createTextNode(traces.map((t) => t.actor + "·" + t.outcome).join(" ｜ ")));
              lockState.appendChild(line);
            }
          } catch (e) {
            lockState.textContent = "锁状态读取失败：" + e.message;
          }
        }
      } catch (e) {
        flash(err, e.message, "err");
      }
    }

    if (shadowForm) {
      shadowForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const fd = new FormData(shadowForm);
        try {
          await api("/api/ply-shadows", {
            method: "POST",
            body: {
              board_id: parseInt(fd.get("board_id"), 10),
              ply_spec: fd.get("ply_spec"),
              scheduled_slot: fd.get("scheduled_slot") || "",
              note: fd.get("note") || "",
            },
          });
          shadowForm.reset();
          flash(err, "已送入影子并丝匣·影子待排；正式栏零改。", "ok");
          reload();
        } catch (e) {
          flash(err, e.message, "err");
        }
      });
    }

    reload();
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
  else if (page === "board") boardPage();
  else if (page === "ply") plyPage();
  else if (page === "skein") skeinPage();
  else if (page === "stubs") stubsPage();
})();
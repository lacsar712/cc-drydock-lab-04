(function () {
  "use strict";
  var PAGE = "seaworth_cert.js";
  var UI = window.DrydockUI;
  var BONE = "drydock-04-正式签发作废草案闸";
  var HY_NAME = "恒岳粮运";

  var state = { formal: [], shadows: [], report: null, selectedId: null, selectedCertNo: null, readonly: false };

  function bannerSaysReadonly() {
    var banner = document.getElementById("session-banner");
    return !!(banner && banner.textContent.indexOf("观察只读") >= 0);
  }

  function isReadonly() {
    return state.readonly || bannerSaysReadonly();
  }

  // common.js 异步拉 /session-info 填充横幅；本页也主动取一次角色，
  // 以便把动态渲染的行内按钮及时置灰（后端 403 是最终硬闸）。
  function refreshSessionRole() {
    return fetch("/session-info", { credentials: "same-origin" })
      .then(function (res) { return res.text(); })
      .then(function (text) {
        var ro = text.indexOf("观察只读") >= 0;
        if (ro !== state.readonly) {
          state.readonly = ro;
          renderShadows();
        }
      })
      .catch(function () { /* 角色未知时以后端 403 为准 */ });
  }

  function pill(text, kind) {
    var span = document.createElement("span");
    span.className = "pill pill-" + (kind || "plain");
    span.textContent = text == null ? "" : String(text);
    return span;
  }

  function statusKind(status) {
    if (status === "正式") { return "formal"; }
    if (status === "草案") { return "draft"; }
    if (status === "作废") { return "void"; }
    if (status === "已归档") { return "archived"; }
    return "plain";
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) { node.className = className; }
    if (text != null) { node.textContent = text; }
    return node;
  }

  function defaultFormalNo(draftNo) {
    if (!draftNo) { return ""; }
    if (/[-_]DR$/i.test(draftNo)) { return draftNo.replace(/[-_]DR$/i, "-FM"); }
    return draftNo + "-FM";
  }

  // ---------------------------------------------------------------- 数据加载
  function loadAll() {
    return Promise.all([
      UI.apiGet("/api/certificates/formal"),
      UI.apiGet("/api/certificates/draft-archive"),
      UI.apiGet("/api/certificates/reconcile"),
    ]).then(function (payloads) {
      state.formal = (payloads[0] && payloads[0].items) || [];
      state.shadows = (payloads[1] && payloads[1].items) || [];
      state.report = payloads[2] || null;
      renderGateStrip();
      renderFormal();
      renderShadows();
    }).catch(function (err) {
      UI.flash(err.message || "闸口数据加载失败", true);
    });
  }

  function renderGateStrip() {
    var host = document.getElementById("gate-strip");
    if (!host) { return; }
    host.innerHTML = "";
    var r = state.report || {};
    var s = r.summary || {};
    var ok = Number(s.misclassified || 0) === 0;
    var line1 = el("div", "gate-line gate-line-" + (ok ? "ok" : "bad"));
    line1.appendChild(el("strong", "", "骨签 " + BONE + "　"));
    line1.appendChild(el("span", "", "闸态：正式齐套 " + (s.formal_ready || 0) +
      " 船 · 纯草案影 " + (s.draft_only || 0) + " 船 · 影子误标 " + (s.misclassified || 0) +
      "（对账须为 0）"));
    host.appendChild(line1);
    var line2 = el("div", "gate-line gate-line-sub",
      "读口分轨：正式列表 GET /api/certificates/formal（cert_gate_snapshots 当前闸键）｜" +
      "草案影投影 GET /api/certificates/draft-archive（独立口，不共用合并口）");
    host.appendChild(line2);
  }

  // ---------------------------------------------------------------- 正式轨
  function renderFormal() {
    UI.renderTable("formal-table", [
      { key: "cert_no", label: "正式证号" },
      { key: "ship_name", label: "船名" },
      {
        key: "status", label: "状态",
        render: function (val) { return pill(val, statusKind(val)); },
      },
      {
        key: "gate_key", label: "签发闸键",
        render: function (val) {
          var span = el("span", "mono-cell", val || "—");
          span.title = val || "";
          return span;
        },
      },
      { key: "issued_at", label: "签发时间" },
      { key: "issued_by", label: "签发人" },
      {
        key: "id", label: "卡片",
        render: function (_val, row) {
          var btn = el("button", "btn btn-card", "卡片详情");
          btn.type = "button";
          btn.addEventListener("click", function () { selectCard(row.id, row.cert_no); });
          return btn;
        },
      },
    ], state.formal);

    // 默认露出恒岳粮运卡片；否则保留已选/首张。
    var preferred = null;
    if (state.selectedCertNo) {
      preferred = state.formal.find(function (r) { return r.cert_no === state.selectedCertNo; });
    }
    if (!preferred && state.selectedId != null) {
      preferred = state.formal.find(function (r) { return Number(r.id) === Number(state.selectedId); });
    }
    if (!preferred) {
      preferred = state.formal.find(function (r) { return r.ship_name === HY_NAME; }) || state.formal[0] || null;
    }
    if (preferred) {
      state.selectedId = preferred.id;
      renderCard(preferred);
    } else {
      var host = document.getElementById("cert-card-detail");
      if (host) { host.innerHTML = ""; host.appendChild(el("div", "cert-card-empty", "正式独占集合为空：尚无落闸正式证。")); }
    }
  }

  function selectCard(id, certNo) {
    state.selectedId = id;
    state.selectedCertNo = certNo || null;
    var row = state.formal.find(function (r) { return Number(r.id) === Number(id); });
    if (row) { renderCard(row); }
  }

  function cardItem(label, value, mono) {
    var item = el("div", "cert-card-item");
    item.appendChild(el("dt", "", label));
    var dd = el("dd", mono ? "mono-cell" : "", value == null || value === "" ? "—" : String(value));
    item.appendChild(dd);
    return item;
  }

  function renderCard(row) {
    var host = document.getElementById("cert-card-detail");
    if (!host) { return; }
    host.innerHTML = "";
    var card = el("div", "cert-card cert-card-formal");
    var head = el("div", "cert-card-head");
    head.appendChild(el("h3", "", "正式证卡片 · " + (row.cert_no || "")));
    head.appendChild(pill(row.status, statusKind(row.status)));
    card.appendChild(head);

    var dl = el("dl", "cert-card-grid");
    dl.appendChild(cardItem("船名", row.ship_name));
    dl.appendChild(cardItem("IMO", row.imo_code, true));
    dl.appendChild(cardItem("证种", row.cert_kind));
    dl.appendChild(cardItem("签发时间", row.issued_at));
    dl.appendChild(cardItem("签发人", row.issued_by));
    dl.appendChild(cardItem("闸键（坞检快照表）", row.gate_key, true));
    dl.appendChild(cardItem("正式集合指纹", row.fingerprint || row.gate_fingerprint, true));
    dl.appendChild(cardItem("转正来源草案 id", row.superseded_by, true));
    dl.appendChild(cardItem("备注", row.remarks));
    card.appendChild(dl);

    var foot = el("div", "cert-card-foot",
      "本卡片数据来自正式独占读口；同船草案与被替代旧证仅在草案影轨留痕，不进入本列表。");
    card.appendChild(foot);
    host.appendChild(card);
  }

  // ---------------------------------------------------------------- 草案影轨
  function renderShadows() {
    UI.renderTable("draft-table", [
      { key: "cert_no", label: "草案/影证号" },
      { key: "ship_name", label: "船名" },
      {
        key: "status", label: "状态",
        render: function (val) { return pill(val, statusKind(val)); },
      },
      {
        key: "current_formal_cert_no", label: "当前独占正式证",
        render: function (val) { return el("span", val ? "mono-cell" : "muted-cell", val || "无"); },
      },
      {
        key: "actionable", label: "按钮态",
        render: function (val) {
          return el("span", val ? "action-yes" : "action-no", val ? "可签发 / 可归档" : "只读（已拆分）");
        },
      },
      {
        key: "disabled_reason", label: "拒因 / 作废联写说明",
        render: function (_val, row) {
          var text = row.disabled_reason || row.void_reason || row.remarks || "";
          var cell = el("span", "reason-cell", text);
          cell.title = text;
          return cell;
        },
      },
      {
        key: "id", label: "操作",
        render: function (_val, row) { return renderActionCell(row); },
      },
    ], state.shadows);
  }

  function renderActionCell(row) {
    var wrap = el("div", "row-actions");
    if (row.actionable) {
      var input = document.createElement("input");
      input.type = "text";
      input.className = "issue-no-input";
      input.value = defaultFormalNo(row.cert_no);
      input.placeholder = "正式证号";
      input.setAttribute("aria-label", "正式证号");
      wrap.appendChild(input);

      var issueBtn = el("button", "btn btn-issue", "正式签发");
      issueBtn.type = "button";
      issueBtn.dataset.action = "issue";
      issueBtn.dataset.id = String(row.id);
      issueBtn.title = "由该草案走 drydock-04 正式签发闸";
      wrap.appendChild(issueBtn);

      var archiveBtn = el("button", "btn btn-archive", "归档");
      archiveBtn.type = "button";
      archiveBtn.dataset.action = "archive";
      archiveBtn.dataset.id = String(row.id);
      archiveBtn.title = "将草案归档为只读投影";
      wrap.appendChild(archiveBtn);

      if (isReadonly()) {
        [input, issueBtn, archiveBtn].forEach(function (n) {
          n.disabled = true;
          n.title = "观察只读账号不可写";
        });
      }
    } else {
      var reason = row.disabled_reason || "草案已终结，投影只读";
      var b1 = el("button", "btn btn-issue btn-dead", "正式签发");
      b1.type = "button"; b1.disabled = true; b1.title = reason;
      var b2 = el("button", "btn btn-archive btn-dead", "归档");
      b2.type = "button"; b2.disabled = true; b2.title = reason;
      wrap.appendChild(b1);
      wrap.appendChild(b2);
      var lock = el("span", "dead-reason-inline", "🔒 " + (row.status === "已归档" ? "已归档只读" : "已作废拆分"));
      wrap.appendChild(lock);
    }
    return wrap;
  }

  // 事件委托：动态行按钮
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest("button[data-action]") : null;
    if (!btn || !document.getElementById("draft-table").contains(btn)) { return; }
    var id = Number(btn.dataset.id);
    var row = state.shadows.find(function (r) { return Number(r.id) === id; });
    if (!row) { return; }
    if (isReadonly()) { UI.flash("观察只读账号不可签发/归档", true); return; }
    if (btn.dataset.action === "issue") {
      var tr = btn.closest("tr");
      var input = tr ? tr.querySelector(".issue-no-input") : null;
      var certNo = input ? input.value.trim() : "";
      if (!certNo) { UI.flash("请填写正式证号", true); return; }
      doIssue(id, certNo);
    } else if (btn.dataset.action === "archive") {
      if (!window.confirm("确认归档草案 " + row.cert_no + "？归档后成为只读投影。")) { return; }
      doArchive(id);
    }
  });

  function doIssue(id, certNo) {
    UI.apiPost("/api/certificates/draft/" + id + "/issue", { cert_no: certNo })
      .then(function (payload) {
        var item = payload.item || {};
        state.selectedCertNo = item.cert_no || certNo;
        UI.flash("正式签发成功，闸键 " + (item.gate_key || "") + "；草案已当场作废拆分", false);
        return loadAll();
      })
      .catch(function (err) {
        UI.flash(err.message || "正式签发被闸口拒绝", true);
        loadAll();
      });
  }

  function doArchive(id) {
    UI.apiPost("/api/certificates/draft/" + id + "/archive", { reason: "页面归档 drydock-04" })
      .then(function () {
        UI.flash("草案已归档为只读投影", false);
        return loadAll();
      })
      .catch(function (err) {
        UI.flash(err.message || "归档被闸口拒绝", true);
        loadAll();
      });
  }

  // ---------------------------------------------------------------- 新建草案表单
  function buildForm() {
    var host = document.getElementById("form-fields");
    if (!host) { return; }
    host.innerHTML = "";
    function field(labelText, name, type, placeholder) {
      var lbl = document.createElement("label");
      lbl.textContent = labelText + " ";
      var input = document.createElement("input");
      input.type = type || "text";
      input.name = name;
      input.dataset.key = name;
      if (placeholder) { input.placeholder = placeholder; }
      lbl.appendChild(input);
      host.appendChild(lbl);
    }
    field("船舶ID ", "ship_id", "number", "如 4 = 恒岳粮运");
    field("草案证号 ", "cert_no", "text", "如 SWC-2026-044-DR");
    field("备注 ", "remarks", "text", "");
  }

  function readForm() {
    var data = {};
    document.querySelectorAll("#action-form [data-key]").forEach(function (node) {
      var key = node.dataset.key;
      data[key] = node.type === "number" ? Number(node.value) : node.value;
    });
    return data;
  }

  document.addEventListener("DOMContentLoaded", function () {
    buildForm();
    refreshSessionRole();
    var form = document.getElementById("action-form");
    if (form) {
      form.addEventListener("submit", function (ev) {
        ev.preventDefault();
        var body = readForm();
        if (!body.ship_id || !body.cert_no) { UI.flash("船舶ID 与草案证号必填", true); return; }
        UI.apiPost("/api/certificates/draft", body).then(function () {
          UI.flash("已写入草案游标（草案影轨）", false);
          loadAll();
        }).catch(function (err) {
          UI.flash(err.message, true);
        });
      });
    }
    loadAll();
  });
})();

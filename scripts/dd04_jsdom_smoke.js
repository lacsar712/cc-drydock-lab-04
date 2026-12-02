#!/usr/bin/env node
/* dd04_jsdom_smoke — 无浏览器环境下的前端真实 DOM 执行冒烟.
 *
 * 用 jsdom 加载 /workspace/frontend/seaworth_cert.html，依次执行
 * common.js 与 pages/seaworth_cert.js，把相对 fetch 桥接到运行中的
 * drydock 服务（默认 http://127.0.0.1:12923，dispatcher 登录态 cookie），
 * 断言：
 *   - 正式独占表渲染恒岳 SWC-2026-044-FM + 闸键；
 *   - 恒岳正式证卡片自动露出（含指纹/闸键）；
 *   - 草案影表中 D 与旧 FM 为终态禁用按钮 + 可读拒因；
 *   - 活动草案 SWC-2026-033-DR 行内签发输入框默认 -FM 且按钮可用；
 *   - 闸态条对账文案、左侧导航、全程无 page error。
 * 结果写 artifacts/dd04/jsdom_render_smoke.json。
 */
const fs = require("fs");
const path = require("path");

const ART = "/workspace/artifacts/dd04";
const FRONTEND = process.env.DD04_FRONTEND || "/workspace/frontend";
const BASE = process.env.DD04_BASE || "http://127.0.0.1:12923";
const JSDOM_MODULE = process.env.JSDOM_MODULE || "/home/node/dd04-jsdom/node_modules/jsdom";

(async () => {
  const { JSDOM } = require(JSDOM_MODULE);
  const result = { bone: "drydock-04-正式签发作废草案闸", base: BASE, ran_at: new Date().toISOString(), checks: [], errors: [] };
  const check = (id, name, ok, detail) => {
    result.checks.push({ id, name, ok: !!ok, detail: detail === undefined ? null : detail });
    console.log(`${ok ? "PASS" : "FAIL"} [jsdom] ${id} ${name}${detail ? " — " + JSON.stringify(detail).slice(0, 220) : ""}`);
  };

  // --- dispatcher 登录拿 cookie（桥接 fetch 时带上） ---
  let cookieHeader = "";
  try {
    const loginResp = await fetch(BASE + "/login", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: "username=dispatcher&password=drydock",
      redirect: "manual",
    });
    const setCookies = typeof loginResp.headers.getSetCookie === "function"
      ? loginResp.headers.getSetCookie() : [];
    cookieHeader = setCookies.map((c) => c.split(";")[0]).join("; ");
    check("login-cookie", "dispatcher 登录取得会话 cookie", !!cookieHeader, { status: loginResp.status, cookie: cookieHeader.slice(0, 60) });
  } catch (e) {
    check("login-cookie", "dispatcher 登录取得会话 cookie", false, String(e));
  }

  const html = fs.readFileSync(path.join(FRONTEND, "seaworth_cert.html"), "utf8");
  const commonJs = fs.readFileSync(path.join(FRONTEND, "js/common.js"), "utf8");
  const pageJs = fs.readFileSync(path.join(FRONTEND, "js/pages/seaworth_cert.js"), "utf8");

  const dom = new JSDOM(html, { url: BASE + "/seaworth-cert", runScripts: "outside-only", pretendToBeVisual: true });
  const { window } = dom;
  window.addEventListener("error", (e) => result.errors.push("window.error: " + (e.message || e.error)));
  window.confirm = () => true;
  window.fetch = (input, init = {}) => {
    const rawUrl = typeof input === "string" ? input : input.url;
    const url = rawUrl.startsWith("http") ? rawUrl : new URL(rawUrl, BASE).toString();
    const headers = new Headers(init.headers || {});
    if (cookieHeader && !headers.has("Cookie")) headers.set("Cookie", cookieHeader);
    return fetch(url, { ...init, headers });
  };

  window.eval(commonJs);
  window.eval(pageJs);
  window.document.dispatchEvent(new window.Event("DOMContentLoaded", { bubbles: true }));

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const deadline = Date.now() + 12000;
  while (Date.now() < deadline) {
    const formalRows = window.document.querySelectorAll("#formal-table tbody tr");
    const shadowRows = window.document.querySelectorAll("#draft-table tbody tr");
    const card = window.document.querySelector("#cert-card-detail .cert-card-formal");
    if (formalRows.length && shadowRows.length && card) break;
    await sleep(150);
  }
  await sleep(500); // 等 /session-info 角色刷新与重渲染

  const doc = window.document;
  const formalText = doc.querySelector("#formal-table")?.textContent || "";
  const shadowText = doc.querySelector("#draft-table")?.textContent || "";
  const cardText = doc.querySelector("#cert-card-detail")?.textContent || "";
  const stripText = doc.querySelector("#gate-strip")?.textContent || "";
  const bannerText = doc.querySelector("#session-banner")?.textContent || "";

  check("rail", "左侧导航渲染 8 个条目且适航页高亮",
    doc.querySelectorAll("#rail-nav .rail-list a").length === 8
    && !!doc.querySelector('#rail-nav a.active[href="/seaworth-cert"]'),
    { links: doc.querySelectorAll("#rail-nav .rail-list a").length });
  check("banner-role", "会话横幅显示 dispatcher（调度写库）", bannerText.includes("dispatcher") && bannerText.includes("调度写库"), bannerText);
  check("gate-strip", "闸态条含骨签与 misclassified=0 文案",
    stripText.includes("drydock-04-正式签发作废草案闸") && stripText.includes("影子误标 0"),
    stripText.slice(0, 260));
  check("formal-rows", "正式独占表至少 1 行且含恒岳新 FM 与闸键",
    /SWC-2026-044-FM/.test(formalText) && /drydock-04-GATE-S0004-C000004/.test(formalText)
    && formalText.includes("恒岳粮运"),
    { rows: doc.querySelectorAll("#formal-table tbody tr").length });
  check("card-hy", "恒岳正式证卡片自动露出：证号/闸键/指纹/IMO",
    cardText.includes("SWC-2026-044-FM") && cardText.includes("drydock-04-GATE-S0004-C000004")
    && cardText.includes("123697f16427d90d") && cardText.includes("9022881"),
    cardText.replace(/\s+/g, " ").slice(0, 400));

  // 草案影行级按钮态
  const findRow = (needle) => Array.from(doc.querySelectorAll("#draft-table tbody tr"))
    .find((tr) => tr.textContent.includes(needle));
  const dRow = findRow("SWC-2026-044-DR");
  const oldRow = findRow("SWC-2025-901-FM");
  const activeRow = findRow("SWC-2026-033-DR");
  check("shadow-d-row-dead", "恒岳替代草案 D 行两个按钮均 disabled 且有锁态/拒因",
    !!dRow && dRow.querySelectorAll("button:disabled").length >= 2
    && /已作废拆分|只读/.test(dRow.textContent) && dRow.textContent.includes("drydock-04-GATE-S0004-C000004"),
    dRow ? dRow.textContent.replace(/\s+/g, " ").slice(0, 300) : "row missing");
  check("shadow-old-fm-dead", "旧正式 FM 影行终态禁用",
    !!oldRow && oldRow.querySelectorAll("button:disabled").length >= 2 && oldRow.textContent.includes("作废"),
    oldRow ? oldRow.textContent.replace(/\s+/g, " ").slice(0, 200) : "row missing");
  if (activeRow) {
    const input = activeRow.querySelector(".issue-no-input");
    const issueBtn = activeRow.querySelector('button[data-action="issue"]');
    const archiveBtn = activeRow.querySelector('button[data-action="archive"]');
    check("shadow-active-draft-controls", "活动草案 SWC-2026-033-DR 行内默认正式号 -FM 且签发/归档按钮可用",
      !!input && input.value === "SWC-2026-033-FM" && !!issueBtn && !issueBtn.disabled
      && !!archiveBtn && !archiveBtn.disabled,
      { inputValue: input && input.value, issueDisabled: issueBtn && issueBtn.disabled, archiveDisabled: archiveBtn && archiveBtn.disabled });
  } else {
    check("shadow-active-draft-controls", "活动草案 SWC-2026-033-DR 行存在", false, "row missing");
  }

  // 点击「卡片详情」按钮不应抛错且仍渲染卡片（事件绑定真实可用）
  let clickOk = true, clickErr = "";
  try {
    const cardBtn = doc.querySelector("#formal-table button.btn-card");
    cardBtn && cardBtn.click();
    await sleep(120);
    clickOk = !!doc.querySelector("#cert-card-detail .cert-card-formal");
  } catch (e) { clickOk = false; clickErr = String(e); }
  check("card-detail-click", "点击卡片详情按钮正常切换/重渲染证卡", clickOk, clickErr || "ok");

  await sleep(200);
  check("no-page-errors", "两份脚本在 jsdom 执行与渲染期间无 window error", result.errors.length === 0, result.errors);

  result.ok = result.checks.every((c) => c.ok) && result.errors.length === 0;
  result.checks_passed = result.checks.filter((c) => c.ok).length;
  result.checks_total = result.checks.length;
  fs.mkdirSync(ART, { recursive: true });
  fs.writeFileSync(path.join(ART, "jsdom_render_smoke.json"), JSON.stringify(result, null, 2), "utf8");
  console.log(`JSDOM_SMOKE ${result.checks_passed}/${result.checks_total} => ${result.ok ? "PASS" : "FAIL"}`);
  dom.window.close();
  process.exit(result.ok ? 0 : 1);
})().catch((e) => {
  console.error("JSDOM_SMOKE_FATAL", e);
  process.exit(2);
});

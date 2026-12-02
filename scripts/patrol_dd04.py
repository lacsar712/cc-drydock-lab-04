#!/usr/bin/env python3
"""patrol_dd04 — drydock-04 收工五页巡检 + 正式/草案分列录屏证据.

骨签：drydock-04-正式签发作废草案闸

按工单固定顺序核五页 04 切口：
  适航放行证 → 船名册 → 出坞贯验 → 缺陷分级 → 扣留匣

脚本对运行中的服务（默认 http://127.0.0.1:12923）执行：
- 等待 /login 可达；dispatcher 登录；
- 幂等复现「恒岳粮运」夹具并完成正式签发闸（已签发则只核契约）；
- 采集签发前/签发后/陈旧重放/observer 只读四个分列帧，产出
  screen_split_dd04.txt / .json / .html（正式轨与草案影两列分列）；
- 五页 HTML/JS/CSS 资源与标记 200 核验 + 对应 API 契约核验；
- 出坞页为恒岳建 EX-DD04-PATROL-* 贯验单并断言 checklist.cert_ready=true
  （不 complete，避免把恒岳推成已出坞而与扣留匣 VAULT-HOLD-07 矛盾）；
- 缺陷页用独立巡逻船走 分级→确认，钉死 defect_triage 不参与适航齐套；
- 扣留匣核 VAULT-HOLD-07 仍「扣留中」且 held_items 含「旧适航证正本」；
- 全量影子对账 misclassified=0；
- 写 patrol_report.json 与 patrol_log.txt；任一检查失败 exit 1。
"""
from __future__ import annotations

import html
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ART_DIR = ROOT / "artifacts" / "dd04"
sys.path.insert(0, str(Path(__file__).resolve().parent))

import race_dd_cert_void_04 as race  # noqa: E402  复用 HttpClient / readable_refusal

BONE = "drydock-04-正式签发作废草案闸"
GATE_PREFIX = "drydock-04-GATE-"
HY_NAME = "恒岳粮运"
HY_IMO = "9022881"
HY_OLD_FORMAL = "SWC-2025-901-FM"
HY_DRAFT = "SWC-2026-044-DR"
HY_NEW_FORMAL = "SWC-2026-044-FM"
VAULT_TAG = "VAULT-HOLD-07"

CHECK_RESULTS: list[dict[str, Any]] = []
LOG_LINES: list[str] = []


def log(msg: str) -> None:
    line = f"[patrol-dd04 {datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    LOG_LINES.append(line)


def check(check_id: str, page: str, name: str, ok: bool, detail: Any = None) -> bool:
    row = {"id": check_id, "page": page, "name": name, "ok": bool(ok),
           "detail": detail if isinstance(detail, (str, int, float, bool, type(None))) else json.loads(
               json.dumps(detail, ensure_ascii=False, default=str))}
    CHECK_RESULTS.append(row)
    log(f"{'PASS' if ok else 'FAIL'} [{page}] {check_id} {name}"
        + (f" — {detail if isinstance(detail, str) else ''}" if detail is not None and isinstance(detail, str) else ""))
    return bool(ok)


def get_text(client: race.HttpClient, path: str, timeout: float = 20.0) -> tuple[int, str]:
    url = client.base + path
    req = urllib.request.Request(url, headers={"Accept": "text/html,*/*"})
    try:
        with client.opener.open(req, timeout=timeout) as resp:
            return int(resp.status), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return 0, f"__FETCH_ERROR__ {type(exc).__name__}: {exc}"


def wait_for_server(base_url: str, timeout_s: float = 60.0) -> None:
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base_url + "/login", timeout=5) as resp:
                if resp.status == 200:
                    log(f"服务可达：{base_url}/login -> 200")
                    return
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(0.5)
    raise RuntimeError(f"等待服务就绪超时: {last}")


def find_ship(client: race.HttpClient, name: str) -> dict[str, Any] | None:
    resp = client.request("GET", "/api/ships")
    for ship in resp["json"].get("items", []):
        if ship.get("ship_name") == name:
            return ship
    return None


def text_table(rows: list[dict[str, Any]], columns: list[tuple[str, str]] | None = None) -> str:
    if not rows:
        return "  （空集合）"
    if columns is None:
        columns = [(k, k) for k in rows[0].keys()]
    lines = []
    for row in rows:
        parts = []
        for key, label in columns:
            val = row.get(key)
            if isinstance(val, (dict, list)):
                val = json.dumps(val, ensure_ascii=False)
            parts.append(f"{label}={'' if val is None else val}")
        lines.append("  • " + " | ".join(parts))
    return "\n".join(lines)


def render_split_txt(frames: list[dict[str, Any]]) -> str:
    out: list[str] = []
    out.append("=" * 100)
    out.append("drydock-04 · 正式签发作废草案闸 · 正式轨 / 草案影 分列录屏（文本帧证据）")
    out.append(f"骨签：{BONE}")
    out.append(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    out.append("说明：左列=正式独占读口 /api/certificates/formal（cert_gate_snapshots 当前闸键）；")
    out.append("      右列=草案影独立只读口 /api/certificates/draft-archive（不共用合并口）。")
    out.append("=" * 100)
    for fr in frames:
        out.append("")
        out.append("#" * 100)
        out.append(f"FRAME {fr['frame']} · {fr['title']}")
        out.append(f"时刻：{fr['at']}")
        out.append("#" * 100)
        out.append("")
        out.append("┌──────────────────────────── 左列 · 正式轨 formal-exclusive ────────────────────────────┐")
        out.append(fr.get("formal_text", "  （无）"))
        out.append("└──────────────────────────────────────────────────────────────────────────────────────┘")
        out.append("")
        out.append("┌──────────────────────── 右列 · 草案影轨 draft-archive-readonly ────────────────────────┐")
        out.append(fr.get("shadow_text", "  （无）"))
        out.append("└──────────────────────────────────────────────────────────────────────────────────────┘")
        if fr.get("actions"):
            out.append("")
            out.append("  本帧动作/重放裁决：")
            for act in fr["actions"]:
                if isinstance(act, dict):
                    verdict = "✓可读拒因/符合预期" if act.get("ok") else "✗异常"
                    out.append(f"    - [{verdict}] {act.get('text', act)}")
                else:
                    out.append(f"    - {act}")
    return "\n".join(out) + "\n"


def render_split_html(frames: list[dict[str, Any]]) -> str:
    parts = ["""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>drydock-04 正式/草案分列录屏</title>
<style>
body{font-family:"Segoe UI","Microsoft YaHei",Consolas,sans-serif;background:#f4f7fa;color:#1a2530;margin:0;padding:24px;}
h1{color:#2c4f6e;font-size:20px;} .bone{display:inline-block;background:linear-gradient(135deg,#f3e3a1,#e3c869);border:1px solid #c9a227;border-radius:999px;padding:2px 12px;font-size:13px;}
.frame{background:#fff;border:1px solid #c5d0db;border-radius:10px;padding:16px;margin:18px 0;box-shadow:0 2px 12px rgba(30,58,82,.12);}
.frame h2{font-size:16px;color:#2c4f6e;margin:0 0 4px;} .at{color:#7a8b9c;font-size:12px;margin-bottom:12px;}
.split{display:grid;grid-template-columns:1fr 1fr;gap:14px;}
.col{border-radius:8px;padding:12px 14px;font-size:13px;line-height:1.6;overflow-x:auto;}
.col-formal{background:#f2faf6;border:1px solid #8cc7a8;border-left:5px solid #2d6a4f;}
.col-shadow{background:#f5f8fc;border:1px solid #b6c6d8;border-left:5px solid #2c4f6e;}
.col h3{margin:0 0 8px;font-size:14px;} .tag{font-family:Consolas,monospace;font-size:11px;padding:1px 6px;border-radius:999px;margin-left:6px;}
.tag-formal{background:#d8f3e3;color:#1d5c40;} .tag-shadow{background:#e7edf5;color:#33506e;}
pre{white-space:pre-wrap;word-break:break-all;margin:0;font-family:Consolas,"Courier New",monospace;font-size:12px;}
.acts{margin-top:10px;font-size:12.5px;color:#6b4a2b;} .act-ok{color:#2d6a4f;font-weight:600;} .act-bad{color:#b33a3a;font-weight:600;}
</style></head><body>
<h1>drydock-04 · 正式签发作废草案闸 — 正式轨 / 草案影 分列录屏帧</h1>
<p><span class="bone">""" + html.escape(BONE) + """</span></p>
"""]
    for fr in frames:
        acts = "".join(
            f"<li class='{'act-ok' if a.get('ok') else 'act-bad'}'>{html.escape(a['text'])}</li>"
            for a in fr.get("actions", [])
        )
        parts.append(f"""<section class="frame"><h2>FRAME {html.escape(str(fr['frame']))} · {html.escape(fr['title'])}</h2>
<div class="at">{html.escape(fr['at'])}</div><div class="split">
<div class="col col-formal"><h3>左列 · 正式独占列表<span class="tag tag-formal">formal-exclusive</span></h3>
<pre>{html.escape(fr.get('formal_text', '（无）'))}</pre></div>
<div class="col col-shadow"><h3>右列 · 草案归档只读投影<span class="tag tag-shadow">draft-archive-readonly</span></h3>
<pre>{html.escape(fr.get('shadow_text', '（无）'))}</pre></div></div>
{"<ul class='acts'>" + acts + "</ul>" if acts else ""}</section>""")
    parts.append("</body></html>")
    return "".join(parts)


def main() -> int:
    t_start = time.perf_counter()
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    base_url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:12923"
    ART_DIR.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    frames: list[dict[str, Any]] = []
    fatal: str | None = None

    try:
        wait_for_server(base_url)
        admin = race.HttpClient(base_url)
        login_status = admin.login()
        check("auth-login", "全局", "dispatcher 登录", login_status == 200, f"login status={login_status}")

        hy = find_ship(admin, HY_NAME)
        check("hy-find", "适航放行证", f"种子船 {HY_NAME}（IMO {HY_IMO}）存在",
              bool(hy) and hy.get("imo_code") == HY_IMO, hy)
        sid = int(hy["id"]) if hy else 4

        # ---- FRAME 0：签发前夹具复现（正式口=旧正式；影口=可点草案 D） ----
        formal0 = admin.request("GET", f"/api/certificates/formal?ship_id={sid}")
        shadow0 = admin.request("GET", f"/api/certificates/draft-archive?ship_id={sid}")
        f0_items = formal0["json"].get("items", [])
        s0_items = shadow0["json"].get("items", [])
        d0 = next((r for r in s0_items if r.get("cert_no") == HY_DRAFT), None)
        old0 = next((r for r in f0_items if r.get("cert_no") == HY_OLD_FORMAL), None)
        frames.append({
            "frame": "F0", "title": "夹具复现：正式签发前，旧正式在正式轨、替代草案在影轨且可点",
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "formal_text": text_table(f0_items, [("cert_no", "正式证号"), ("status", "状态"),
                                                  ("gate_key", "闸键"), ("ship_name", "船名")]),
            "shadow_text": text_table(s0_items, [("cert_no", "影证号"), ("status", "状态"),
                                                 ("actionable", "可操作"), ("disabled_reason", "拒因")]),
            "actions": [],
        })
        check("fixture-before-formal", "适航放行证",
              "签发前正式口挂旧正式 SWC-2025-901-FM（回填闸）", bool(old0) and old0.get("gate_key", "").startswith(GATE_PREFIX),
              [r.get("cert_no") for r in f0_items])
        check("fixture-before-draft-clickable", "适航放行证",
              "签发前替代草案 SWC-2026-044-DR 在影口且 actionable=True（复现「草案钮仍可点」）",
              bool(d0) and d0.get("actionable") is True and d0.get("port") == "draft-archive-readonly",
              {k: (d0 or {}).get(k) for k in ("id", "status", "actionable", "port")})

        # ---- 幂等执行 04 主闸：D -> SWC-2026-044-FM ----
        issue_action: dict[str, Any] = {}
        already = any(r.get("cert_no") == HY_NEW_FORMAL for r in f0_items)
        d_id = int(d0["id"]) if d0 else None
        if already:
            log(f"恒岳新正式证 {HY_NEW_FORMAL} 已存在，巡检跳过签发（幂等复核）")
            issue_resp = {"status": 200, "json": {"ok": True, "item": next(
                (r for r in f0_items if r.get("cert_no") == HY_NEW_FORMAL), {})}, "ms": 0}
            issue_action = {"text": f"幂等跳过：{HY_NEW_FORMAL} 已落闸（前轮巡检已签发）", "ok": True}
        else:
            if d_id is None:
                raise RuntimeError("找不到恒岳草案 SWC-2026-044-DR，无法执行巡检签发")
            issue_resp = admin.request("POST", f"/api/certificates/draft/{d_id}/issue",
                                       {"cert_no": HY_NEW_FORMAL})
            issue_action = {
                "text": f"POST /api/certificates/draft/{d_id}/issue {HY_NEW_FORMAL} -> "
                        f"{issue_resp['status']} gate={(issue_resp['json'].get('item') or {}).get('gate_key')}",
                "ok": issue_resp["status"] == 200 and bool(issue_resp["json"].get("ok")),
            }
            log(issue_action["text"])
        check("hy-issue-gate", "适航放行证",
              "恒岳草案经 04 闸签发 SWC-2026-044-FM 成功并返回 drydock-04-GATE 闸键",
              issue_resp["status"] == 200
              and str((issue_resp["json"].get("item") or {}).get("gate_key", "")).startswith(GATE_PREFIX),
              issue_resp["json"].get("error") or (issue_resp["json"].get("item") or {}).get("gate_key"))

        # ---- FRAME 1/2：签发后双轨终态 ----
        formal1 = admin.request("GET", f"/api/certificates/formal?ship_id={sid}")
        shadow1 = admin.request("GET", f"/api/certificates/draft-archive?ship_id={sid}")
        recon1 = admin.request("GET", "/api/certificates/reconcile")
        f1_items = formal1["json"].get("items", [])
        s1_items = shadow1["json"].get("items", [])
        new_fm = next((r for r in f1_items if r.get("cert_no") == HY_NEW_FORMAL), None)
        d1 = next((r for r in s1_items if r.get("cert_no") == HY_DRAFT), None)
        old1 = next((r for r in s1_items if r.get("cert_no") == HY_OLD_FORMAL), None)

        frames.append({
            "frame": "F1", "title": "正式签发后 · 正式轨独占集合（恒岳卡片数据来源）",
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "formal_text": text_table(f1_items, [("cert_no", "正式证号"), ("ship_name", "船名"),
                                                 ("status", "状态"), ("gate_key", "闸键"),
                                                 ("fingerprint", "指纹"), ("issued_by", "签发人")]),
            "shadow_text": text_table(s1_items, [("cert_no", "影证号"), ("status", "状态"),
                                                ("current_formal_cert_no", "当前正式"),
                                                ("actionable", "可操作"), ("disabled_reason", "拒因")]),
            "actions": [issue_action],
        })

        check("formal-exclusive-hy", "适航放行证",
              f"正式口恒岳恰一条且为 {HY_NEW_FORMAL}，带闸键/指纹，port=formal-exclusive",
              formal1["json"].get("port") == "formal-exclusive"
              and len(f1_items) == 1 and new_fm is not None
              and str(new_fm.get("gate_key", "")).startswith(GATE_PREFIX)
              and bool(new_fm.get("fingerprint")),
              {"port": formal1["json"].get("port"), "cert_nos": [r.get("cert_no") for r in f1_items],
               "gate_key": (new_fm or {}).get("gate_key"), "fingerprint": (new_fm or {}).get("fingerprint")})
        check("shadow-draft-split", "适航放行证",
              "源草案 D 当场拆为「作废」、actionable=False、read_only=True 且拒因可读",
              bool(d1) and d1.get("status") == "作废" and d1.get("actionable") is False
              and d1.get("read_only") is True
              and any(k in (d1.get("disabled_reason") or "") for k in ("闸", "草案", "拆分", "作废")),
              (d1 or {}).get("disabled_reason"))
        check("shadow-old-formal-void", "适航放行证",
              f"旧正式 {HY_OLD_FORMAL} 同事务被替代并进入影轨（状态=作废，不计正式）",
              bool(old1) and old1.get("status") == "作废" and old1.get("actionable") is False,
              {k: (old1 or {}).get(k) for k in ("status", "disabled_reason")})
        check("two-ports-not-merged", "适航放行证",
              "两口 port 标记不同且正式证不出现在影口（无共用合并口）",
              shadow1["json"].get("port") == "draft-archive-readonly"
              and all(r.get("cert_no") != HY_NEW_FORMAL for r in s1_items),
              {"formal_port": formal1["json"].get("port"), "shadow_port": shadow1["json"].get("port")})

        # ---- FRAME 3：陈旧重放（重复签发 / 重复归档）必须 4xx 可读拒因 ----
        replay_actions = []
        d_id_after = int(d1["id"]) if d1 else d_id
        rep_issue = admin.request("POST", f"/api/certificates/draft/{d_id_after}/issue",
                                  {"cert_no": HY_NEW_FORMAL})
        rep_archive = admin.request("POST", f"/api/certificates/draft/{d_id_after}/archive",
                                    {"reason": "巡检陈旧重放"})
        replay_actions.append({
            "text": f"重放 issue D -> {rep_issue['status']} {rep_issue['json'].get('code')}：{rep_issue['json'].get('error')}",
            "ok": race.readable_refusal(rep_issue),
        })
        replay_actions.append({
            "text": f"重放 archive D -> {rep_archive['status']} {rep_archive['json'].get('code')}：{rep_archive['json'].get('error')}",
            "ok": race.readable_refusal(rep_archive),
        })
        frames.append({
            "frame": "F2", "title": "闸口拒回刷：对已拆分草案的重复签发/归档均被拒（可读拒因）",
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "formal_text": text_table(f1_items, [("cert_no", "正式证号"), ("gate_key", "闸键")]),
            "shadow_text": text_table([d1, old1], [("cert_no", "影证号"), ("status", "状态"),
                                                    ("actionable", "可操作"), ("disabled_reason", "拒因")]),
            "actions": replay_actions,
        })
        check("replay-issue-rejected", "适航放行证", "对已拆分草案重复签发 → 4xx 且拒因可读",
              race.readable_refusal(rep_issue),
              {"status": rep_issue["status"], "code": rep_issue["json"].get("code"),
               "error": rep_issue["json"].get("error")})
        check("replay-archive-rejected", "适航放行证", "对已拆分草案重复归档 → 4xx 且拒因可读",
              race.readable_refusal(rep_archive),
              {"status": rep_archive["status"], "code": rep_archive["json"].get("code"),
               "error": rep_archive["json"].get("error")})
        formal_after_replay = admin.request("GET", f"/api/certificates/formal?ship_id={sid}")
        check("replay-no-growth", "适航放行证", "重放后正式独占集合仍恰一条（不双成功、不增长）",
              len(formal_after_replay["json"].get("items", [])) == 1
              and formal_after_replay["json"]["items"][0]["cert_no"] == HY_NEW_FORMAL,
              [r.get("cert_no") for r in formal_after_replay["json"].get("items", [])])

        # ---- FRAME 4：observer 只读守卫 ----
        obs = race.HttpClient(base_url)
        obs_login = obs.login("observer", "drydock")
        obs_issue = obs.request("POST", f"/api/certificates/draft/{d_id_after}/issue",
                                {"cert_no": "SHOULD-NOT-HAPPEN-FM"})
        obs_archive = obs.request("POST", f"/api/certificates/draft/{d_id_after}/archive",
                                  {"reason": "observer 巡检"})
        frames.append({
            "frame": "F3", "title": "观察只读账号 observer 的写请求被 403 拦截",
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "formal_text": text_table(f1_items, [("cert_no", "正式证号"), ("gate_key", "闸键")]),
            "shadow_text": text_table(s1_items, [("cert_no", "影证号"), ("status", "状态"),
                                                  ("actionable", "可操作")]),
            "actions": [
                {"text": f"observer 登录 status={obs_login}；issue -> {obs_issue['status']} "
                         f"{obs_issue['json'].get('error')}",
                 "ok": obs_issue["status"] == 403},
                {"text": f"observer archive -> {obs_archive['status']} {obs_archive['json'].get('error')}",
                 "ok": obs_archive["status"] == 403},
            ],
        })
        check("observer-403", "适航放行证", "observer 签发/归档均 403 只读守卫",
              obs_login == 200 and obs_issue["status"] == 403 and obs_archive["status"] == 403,
              {"issue": obs_issue["status"], "archive": obs_archive["status"]})

        # ---- 页面资源与标记（第 1 页：适航放行证） ----
        page_status, page_html = get_text(admin, "/seaworth-cert")
        js_status, js_text = get_text(admin, "/static/js/pages/seaworth_cert.js")
        css_status, css_text = get_text(admin, "/static/css/drydock.css")
        check("page-seaworth-html", "适航放行证", "GET /seaworth-cert 200 且含骨签/双轨容器",
              page_status == 200 and BONE in page_html
              and 'id="formal-table"' in page_html and 'id="cert-card-detail"' in page_html
              and 'id="draft-table"' in page_html and "gate-strip" in page_html,
              f"status={page_status} bytes={len(page_html)}")
        check("page-seaworth-js", "适航放行证", "seaworth_cert.js 200 且对接三个分轨口与卡片/拒因渲染",
              js_status == 200 and "/api/certificates/formal" in js_text
              and "/api/certificates/draft-archive" in js_text
              and "/api/certificates/reconcile" in js_text and "disabled_reason" in js_text
              and "cert-card-detail" in js_text, f"status={js_status} bytes={len(js_text)}")
        check("page-seaworth-css", "适航放行证", "drydock.css 200 且含 04 双轨样式",
              css_status == 200 and ".cert-card" in css_text and ".track-formal" in css_text
              and ".bone-tag" in css_text, f"status={css_status} bytes={len(css_text)}")

        # ---- 第 2 页：船名册 ----
        ships_page_status, ships_page_html = get_text(admin, "/ships")
        ships_js_status, ships_js_text = get_text(admin, "/static/js/pages/ships.js")
        ships_api = admin.request("GET", "/api/ships")
        hy_row = next((r for r in ships_api["json"].get("items", []) if r.get("ship_name") == HY_NAME), None)
        readiness = admin.request("GET", f"/api/ships/{sid}/cert-readiness")
        check("page-ships-assets", "船名册", "船名册 HTML/JS 200 且 JS 含正式证列（formal_cert_no/cert_gate_key）",
              ships_page_status == 200 and ships_js_status == 200
              and "formal_cert_no" in ships_js_text and "cert_gate_key" in ships_js_text,
              f"html={ships_page_status} js={ships_js_status}")
        check("ships-row-formal-cert", "船名册",
              f"/api/ships 恒岳行挂独占正式证 {HY_NEW_FORMAL} 与闸键",
              bool(hy_row) and hy_row.get("formal_cert_no") == HY_NEW_FORMAL
              and str(hy_row.get("cert_gate_key", "")).startswith(GATE_PREFIX),
              {k: (hy_row or {}).get(k) for k in ("formal_cert_no", "cert_gate_key", "formal_cert_status")})
        check("ships-cert-readiness", "船名册",
              "/api/ships/{id}/cert-readiness 为 formal-exclusive 且 formal_ready=true",
              readiness["status"] == 200 and readiness["json"].get("port") == "formal-exclusive"
              and readiness["json"].get("formal_ready") is True
              and str(readiness["json"].get("gate_key", "")).startswith(GATE_PREFIX),
              readiness["json"])

        # ---- 第 3 页：出坞贯验 ----
        exit_page_status, _ = get_text(admin, "/exit-survey")
        exit_js_status, exit_js_text = get_text(admin, "/static/js/pages/exit_survey.js")
        survey_no = f"EX-DD04-PATROL-{run_id[-6:]}"
        survey_resp = admin.request("POST", "/api/surveys",
                                    {"ship_id": sid, "survey_no": survey_no})
        checklist = {}
        if survey_resp["status"] in (200, 201) and survey_resp["json"].get("item"):
            raw_cl = survey_resp["json"]["item"].get("checklist_json") or "{}"
            try:
                checklist = json.loads(raw_cl) if isinstance(raw_cl, str) else raw_cl
            except json.JSONDecodeError:
                checklist = {}
        survey_list = admin.request("GET", f"/api/surveys?ship_id={sid}")
        check("page-exit-assets", "出坞贯验", "出坞贯验 HTML/JS 200",
              exit_page_status == 200 and exit_js_status == 200,
              f"html={exit_page_status} js={exit_js_status} bytes={len(exit_js_text)}")
        check("exit-checklist-cert-ready", "出坞贯验",
              f"为恒岳建贯验单 {survey_no}，checklist.cert_ready=true（闸轨正式证；不 complete）",
              survey_resp["status"] in (200, 201) and checklist.get("cert_ready") is True
              and any(s.get("survey_no") == survey_no for s in survey_list["json"].get("items", [])),
              {"status": survey_resp["status"], "checklist": checklist,
               "error": survey_resp["json"].get("error")})
        # 明确不调用 complete：恒岳保持扣留复核叙事，VAULT-HOLD-07 不被本巡检放行。
        hy_after_survey = find_ship(admin, HY_NAME)
        check("exit-not-completed", "出坞贯验",
              "巡检贯验单保持「待贯验/未放行」，未触发船态转已出坞",
              survey_resp["json"].get("item", {}).get("result") == "待贯验"
              and survey_resp["json"].get("item", {}).get("gate_clearance") == "未放行",
              {"result": survey_resp["json"].get("item", {}).get("result"),
               "gate_clearance": survey_resp["json"].get("item", {}).get("gate_clearance"),
               "ship_dock_status": (hy_after_survey or {}).get("dock_status")})

        # ---- 第 4 页：缺陷分级（defect_triage 零耦合钉死） ----
        defect_page_status, _ = get_text(admin, "/defect-grading")
        defect_js_status, _ = get_text(admin, "/static/js/pages/defect_grading.js")
        defects_api = admin.request("GET", "/api/defects")
        seeded_codes = {d.get("defect_code") for d in defects_api["json"].get("items", [])}
        patrol_tag = run_id[-6:]
        p_ship = admin.request("POST", "/api/ships", {
            "imo_code": f"PD{patrol_tag}"[:20],
            "ship_name": f"巡检缺陷船-{patrol_tag}",
            "ship_type": "多用途", "gross_tonnage": 8000, "flag_state": "中国",
        })
        p_sid = int(p_ship["json"]["item"]["id"])
        p_draft = admin.request("POST", "/api/certificates/draft", {
            "ship_id": p_sid, "cert_no": f"SWC-DD04-PATROL-{patrol_tag}-DR",
            "remarks": "巡检缺陷页独立性夹具",
        })
        p_did = int(p_draft["json"]["item"]["id"])
        defect_code = f"DEF-DD04-PATROL-{patrol_tag}"
        grade_resp = admin.request("POST", "/api/defects", {
            "ship_id": p_sid, "defect_code": defect_code,
            "location": "巡检夹具位置", "grade": "A",
            "description": "04 巡检：A级缺陷已确认也不得把草案影救成正式齐套",
        })
        p_defect_id = int(grade_resp["json"]["item"]["id"])
        confirm_resp = admin.request("POST", f"/api/defects/{p_defect_id}/confirm", {})
        p_defects = admin.request("GET", f"/api/defects?ship_id={p_sid}")
        p_recon = admin.request("GET", f"/api/certificates/reconcile?ship_id={p_sid}")
        p_entry = (p_recon["json"].get("ships") or [{}])[0]
        p_readiness = admin.request("GET", f"/api/ships/{p_sid}/cert-readiness")
        check("page-defect-assets", "缺陷分级", "缺陷分级 HTML/JS 200 且种子缺陷在账",
              defect_page_status == 200 and defect_js_status == 200
              and {"DEF-HULL-01", "DEF-HULL-09"} <= seeded_codes,
              f"html={defect_page_status} js={defect_js_status} seeded={sorted(seeded_codes)}")
        check("defect-confirmed-no-cert-rescue", "缺陷分级",
              "巡逻船 A 级缺陷已确认，但草案船对账仍 draft_only/formal_ready=False/无闸键，"
              "缺陷分级不参与适航齐套（defect_triage 单点救不齐三红）",
              confirm_resp["status"] == 200
              and confirm_resp["json"]["item"].get("status") == "已确认"
              and any(d.get("defect_code") == defect_code and d.get("status") == "已确认"
                      for d in p_defects["json"].get("items", []))
              and p_entry.get("draft_only") is True and p_entry.get("formal_ready") is False
              and p_entry.get("gate_key") is None
              and p_readiness["json"].get("formal_ready") is False,
              {"defect_status": confirm_resp["json"].get("item", {}).get("status"),
               "recon": {k: p_entry.get(k) for k in ("formal_ready", "draft_only", "gate_key", "flags")},
               "readiness": p_readiness["json"]})

        # ---- 第 5 页：扣留匣 ----
        vault_page_status, _ = get_text(admin, "/detention-vault")
        vault_js_status, _ = get_text(admin, "/static/js/pages/detention_vault.js")
        vault_api = admin.request("GET", "/api/vault")
        hold = next((v for v in vault_api["json"].get("items", [])
                     if v.get("vault_tag") == VAULT_TAG and v.get("ship_id") == sid), None)
        held_items = (hold or {}).get("held_items") or ""
        check("page-vault-assets", "扣留匣", "扣留匣 HTML/JS 200",
              vault_page_status == 200 and vault_js_status == 200,
              f"html={vault_page_status} js={vault_js_status}")
        check("vault-hold-07", "扣留匣",
              f"{VAULT_TAG} 仍「扣留中」且 held_items 含「旧适航证正本」（巡检不放行）",
              bool(hold) and hold.get("status") == "扣留中" and "旧适航证正本" in held_items,
              {k: (hold or {}).get(k) for k in ("vault_tag", "status", "held_items", "reason")})

        # ---- 全量影子对账终裁 ----
        final_recon = admin.request("GET", "/api/certificates/reconcile")
        fr = final_recon["json"]
        hy_entry = next((s for s in fr.get("ships", []) if s.get("ship_id") == sid), None)
        hy_shadow_nos = {s.get("cert_no"): s for s in (hy_entry or {}).get("shadows", [])}
        check("reconcile-bone-and-zero-misclass", "全局对账",
              "影子对账骨签全等且 summary.misclassified=0",
              fr.get("bone") == BONE and fr.get("mode") == "formal-exclusive-track-a"
              and fr.get("summary", {}).get("misclassified") == 0,
              fr.get("summary"))
        check("reconcile-hy-track-split", "全局对账",
              "恒岳对账 formal_ready=True；D 与旧 FM 均在影册且 counts_as_formal=False",
              bool(hy_entry) and hy_entry.get("formal_ready") is True
              and HY_DRAFT in hy_shadow_nos and HY_OLD_FORMAL in hy_shadow_nos
              and hy_shadow_nos[HY_DRAFT].get("counts_as_formal") is False
              and hy_shadow_nos[HY_OLD_FORMAL].get("counts_as_formal") is False
              and hy_entry.get("formal_cert_no") == HY_NEW_FORMAL,
              {"gate_key": (hy_entry or {}).get("gate_key"),
               "formal_cert_no": (hy_entry or {}).get("formal_cert_no"),
               "shadow_nos": sorted(hy_shadow_nos)})

        elapsed = round(time.perf_counter() - t_start, 2)
        failed = [c for c in CHECK_RESULTS if not c["ok"]]
        verdict = "ALL_PASS" if not failed else f"{len(failed)}_CHECKS_FAILED"
        time_self_check = "通过" if elapsed < 300 else "超时复核"

        report = {
            "bone": BONE,
            "script": "scripts/patrol_dd04.py",
            "run_id": run_id,
            "base_url": base_url,
            "started_at": started_at,
            "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed_s": elapsed,
            "time_self_check": time_self_check,
            "verdict": verdict,
            "checks_total": len(CHECK_RESULTS),
            "checks_passed": len(CHECK_RESULTS) - len(failed),
            "checks_failed": len(failed),
            "checks": CHECK_RESULTS,
            "frames": frames,
            "final_reconcile_summary": fr.get("summary"),
        }
        (ART_DIR / "patrol_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (ART_DIR / "screen_split_dd04.json").write_text(
            json.dumps({"bone": BONE, "generated_at": report["finished_at"], "frames": frames},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        (ART_DIR / "screen_split_dd04.txt").write_text(render_split_txt(frames), encoding="utf-8")
        (ART_DIR / "screen_split_dd04.html").write_text(render_split_html(frames), encoding="utf-8")
        (ART_DIR / "patrol_log.txt").write_text("\n".join(LOG_LINES) + "\n", encoding="utf-8")

        log(f"巡检完成：{report['checks_passed']}/{report['checks_total']} 通过，"
            f"耗时 {elapsed}s，耗时自检：{time_self_check}")
        log(f"产物：{ART_DIR}/patrol_report.json, patrol_log.txt, "
            f"screen_split_dd04.{{txt,json,html}}")
        log(f"PATROL_DD04 order=适航放行证→船名册→出坞贯验→缺陷分级→扣留匣 "
            f"checks={report['checks_passed']}/{report['checks_total']} verdict={verdict} "
            f"耗时自检：{time_self_check}")
        return 0 if not failed else 1

    except Exception as exc:  # noqa: BLE001
        fatal = f"{type(exc).__name__}: {exc}"
        log(f"PATROL_DD04 FATAL {fatal}")
        elapsed = round(time.perf_counter() - t_start, 2)
        (ART_DIR / "patrol_log.txt").write_text("\n".join(LOG_LINES) + f"\nFATAL {fatal}\n", encoding="utf-8")
        try:
            (ART_DIR / "patrol_report.json").write_text(json.dumps({
                "bone": BONE, "verdict": "FATAL", "fatal": fatal,
                "elapsed_s": elapsed, "checks": CHECK_RESULTS, "frames": frames,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        return 2


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""race_dd_cert_void_04 — drydock-04 并发双请求压迫脚本.

骨签：drydock-04-正式签发作废草案闸

每一轮（--p6 对，默认 120，目标 P6 > 110）：
1. 主控顺序建独立争用船 + 独立草案游标（每对互不相同）；
2. 2*P6 个工作线程各自登录 dispatcher，在同一个 Barrier(2*P6) 上同刻释放，
   每对的两个请求分别打向同一草案：
     - POST /api/certificates/draft/{did}/issue   （正式签发，证号 -FM）
     - POST /api/certificates/draft/{did}/archive （草案归档）
3. 逐对裁决不变量：恰一方成功（2xx ok=true），败方 4xx 且拒因可读；
   再经正式独占口 /api/certificates/formal 与草案影口
   /api/certificates/draft-archive 回读终态，核对闸快照与草案拆分状态；
4. 拉 /api/certificates/reconcile 核对全库 misclassified == 0；
5. 写 artifacts/dd04/race_report_<run_id>.json 与 race_report_latest.json。

退出码：全部不变量通过 → 0；任一违例 → 1。

用法：
  python3 scripts/race_dd_cert_void_04.py --base-url http://127.0.0.1:12925 --p6 120
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import random
import string
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ART_DIR = ROOT / "artifacts" / "dd04"
GATE_PREFIX = "drydock-04-GATE-"
READABLE_KEYWORDS = ("闸", "草案", "拆分", "作废", "归档", "签发", "游标", "拒绝", "已")
TARGET_P6 = 110


def log(msg: str) -> None:
    print(f"[race-dd04 {datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


class HttpClient:
    """每线程独立 cookie 罐的极简 JSON HTTP 客户端。"""

    def __init__(self, base_url: str) -> None:
        self.base = base_url.rstrip("/")
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookies)
        )

    def login(self, username: str = "dispatcher", password: str = "drydock") -> int:
        data = urllib.parse.urlencode({"username": username, "password": password}).encode("utf-8")
        req = urllib.request.Request(self.base + "/login", data=data, method="POST")
        with self.opener.open(req, timeout=30) as resp:
            resp.read()
            return int(resp.status)

    def request(self, method: str, path: str, body: dict[str, Any] | None = None,
                timeout: float = 45.0) -> dict[str, Any]:
        url = self.base + path
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        started = time.perf_counter()
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                status = int(resp.status)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            status = int(exc.code)
        except Exception as exc:  # 连接级失败也要进入裁决而不是炸线程
            elapsed = round((time.perf_counter() - started) * 1000, 2)
            return {"status": 0, "json": {"error": f"{type(exc).__name__}: {exc}"}, "ms": elapsed}
        elapsed = round((time.perf_counter() - started) * 1000, 2)
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"_raw": raw[:800]}
        return {"status": status, "json": payload, "ms": elapsed}


def readable_refusal(resp: dict[str, Any]) -> bool:
    if resp.get("status", 0) >= 400 and resp.get("status") < 500:
        msg = str(resp.get("json", {}).get("error") or "")
        return any(k in msg for k in READABLE_KEYWORDS)
    return False


def build_pairs(admin: HttpClient, p6: int, tag: str) -> list[dict[str, Any]]:
    pairs: list[dict[str, Any]] = []
    for i in range(1, p6 + 1):
        imo = f"R{tag}{i:04d}"[:20]
        ship_name = f"争用船-{tag}-{i:03d}"
        ship_resp = admin.request("POST", "/api/ships", {
            "imo_code": imo,
            "ship_name": ship_name,
            "ship_type": "散货船",
            "gross_tonnage": 12000 + i,
            "flag_state": "中国",
        })
        if ship_resp["status"] not in (200, 201) or not ship_resp["json"].get("item"):
            raise RuntimeError(f"建争用船失败 pair={i}: {ship_resp}")
        sid = int(ship_resp["json"]["item"]["id"])
        draft_no = f"SWC-DD04R-{tag}-{i:03d}-DR"
        formal_no = f"SWC-DD04R-{tag}-{i:03d}-FM"
        draft_resp = admin.request("POST", "/api/certificates/draft", {
            "ship_id": sid,
            "cert_no": draft_no,
            "remarks": "race_dd_cert_void_04 争用夹具",
        })
        if draft_resp["status"] not in (200, 201) or not draft_resp["json"].get("item"):
            raise RuntimeError(f"建草案失败 pair={i} sid={sid}: {draft_resp}")
        did = int(draft_resp["json"]["item"]["id"])
        pairs.append({"i": i, "ship_id": sid, "draft_id": did,
                      "draft_no": draft_no, "formal_no": formal_no})
    return pairs


def run_race(base_url: str, p6: int, run_id: str) -> dict[str, Any]:
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.perf_counter()
    tag = run_id.replace("-", "")[-10:]
    admin = HttpClient(base_url)
    login_status = admin.login()
    if login_status not in (200, 303):
        raise RuntimeError(f"主控登录失败 status={login_status}")
    # 登录态可用性核验（写口守卫对未登录返回 403）。
    probe = admin.request("GET", "/api/ships")
    if probe["status"] != 200:
        raise RuntimeError(f"主控会话不可用: {probe}")

    log(f"夹具准备：顺序创建 {p6} 条争用船+草案 …")
    pairs = build_pairs(admin, p6, tag)
    log(f"夹具就绪：{len(pairs)} 对；2*{p6}={2 * p6} 个工作线程将同刻释放")

    barrier = threading.Barrier(2 * p6)
    outcomes: dict[int, dict[str, dict[str, Any]]] = {p["i"]: {} for p in pairs}
    threads: list[threading.Thread] = []

    def worker(pair: dict[str, Any], kind: str) -> None:
        idx = pair["i"]
        try:
            client = HttpClient(base_url)
            client.login()
            barrier.wait(timeout=120)
            if kind == "issue":
                outcomes[idx]["issue"] = client.request(
                    "POST", f"/api/certificates/draft/{pair['draft_id']}/issue",
                    {"cert_no": pair["formal_no"]}, timeout=60,
                )
            else:
                outcomes[idx]["archive"] = client.request(
                    "POST", f"/api/certificates/draft/{pair['draft_id']}/archive",
                    {"reason": "race-archive-04 同刻归档"}, timeout=60,
                )
        except threading.BrokenBarrierError:
            outcomes[idx][kind] = {"status": 0, "json": {"error": "Barrier 破裂"}, "ms": 0}
        except Exception as exc:  # noqa: BLE001
            outcomes[idx][kind] = {"status": 0,
                                  "json": {"error": f"{type(exc).__name__}: {exc}"}, "ms": 0}

    for pair in pairs:
        t1 = threading.Thread(target=worker, args=(pair, "issue"), name=f"issue-{pair['i']}")
        t2 = threading.Thread(target=worker, args=(pair, "archive"), name=f"archive-{pair['i']}")
        threads.extend((t1, t2))
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=180)
    alive = [t.name for t in threads if t.is_alive()]
    if alive:
        raise RuntimeError(f"争用线程超时未结束: {alive[:5]}")

    elapsed_s = round(time.perf_counter() - t0, 3)
    log(f"并发请求全部返回，耗时 {elapsed_s}s；开始经双读口回读终态裁决 …")

    checker = HttpClient(base_url)
    checker.login()
    pair_reports: list[dict[str, Any]] = []
    totals = {"issue_wins": 0, "archive_wins": 0, "double_success": 0,
              "double_failure": 0, "unreadable_refusal": 0, "invariant_violations": 0}
    latencies: list[float] = []

    for pair in pairs:
        idx = pair["i"]
        io = outcomes[idx].get("issue", {"status": 0, "json": {"error": "缺结果"}})
        ao = outcomes[idx].get("archive", {"status": 0, "json": {"error": "缺结果"}})
        latencies.extend([io.get("ms", 0), ao.get("ms", 0)])
        issue_ok = io["status"] == 200 and bool(io["json"].get("ok"))
        archive_ok = ao["status"] == 200 and bool(ao["json"].get("ok"))
        issue_refusal_readable = readable_refusal(io)
        archive_refusal_readable = readable_refusal(ao)

        formal_resp = checker.request("GET", f"/api/certificates/formal?ship_id={pair['ship_id']}")
        shadow_resp = checker.request("GET", f"/api/certificates/draft-archive?ship_id={pair['ship_id']}")
        formal_items = formal_resp["json"].get("items", []) if formal_resp["status"] == 200 else []
        shadow_items = shadow_resp["json"].get("items", []) if shadow_resp["status"] == 200 else []
        draft_row = next((r for r in shadow_items if int(r.get("id") or 0) == pair["draft_id"]), None)

        violations: list[str] = []
        # 1) 成败恰好一方。
        if issue_ok and archive_ok:
            totals["double_success"] += 1
            violations.append("双成功：issue 与 archive 均 200")
        if (not issue_ok) and (not archive_ok):
            totals["double_failure"] += 1
            violations.append("双失败：两个请求都未成功")
        # 2) 败方必须是 4xx 且拒因可读。
        if issue_ok and not archive_ok and not archive_refusal_readable:
            totals["unreadable_refusal"] += 1
            violations.append(f"归档败方拒因不可读/status={ao['status']} error={ao['json'].get('error')}")
        if archive_ok and not issue_ok and not issue_refusal_readable:
            totals["unreadable_refusal"] += 1
            violations.append(f"签发败方拒因不可读/status={io['status']} error={io['json'].get('error')}")
        if (not issue_ok and not archive_ok):
            if not (issue_refusal_readable and archive_refusal_readable):
                totals["unreadable_refusal"] += 1

        # 3) 读口终态与胜方一致。
        winner = "issue" if issue_ok else ("archive" if archive_ok else "none")
        if winner == "issue":
            totals["issue_wins"] += 1
            if len(formal_items) != 1 or formal_items[0].get("cert_no") != pair["formal_no"]:
                violations.append(f"正式口终态异常: {[r.get('cert_no') for r in formal_items]}")
            else:
                gate_key = formal_items[0].get("gate_key") or ""
                if not gate_key.startswith(GATE_PREFIX):
                    violations.append(f"正式行缺闸键前缀: {gate_key}")
                if not formal_items[0].get("fingerprint"):
                    violations.append("正式行缺指纹")
            if not draft_row or draft_row.get("status") != "作废" or draft_row.get("actionable") is not False:
                violations.append(f"源草案未当场拆为作废只读: {draft_row and {k: draft_row.get(k) for k in ('status','actionable','read_only')}}")
            elif not any(k in (draft_row.get("disabled_reason") or "") for k in READABLE_KEYWORDS):
                violations.append("草案影行缺可读拒因")
        elif winner == "archive":
            totals["archive_wins"] += 1
            if formal_items:
                violations.append(f"归档胜后正式口不应有证: {[r.get('cert_no') for r in formal_items]}")
            if not draft_row or draft_row.get("status") != "已归档" or draft_row.get("actionable") is not False:
                violations.append(f"源草案未归档只读: {draft_row and {k: draft_row.get(k) for k in ('status','actionable')}}")

        if violations:
            totals["invariant_violations"] += 1

        pair_reports.append({
            "pair": idx,
            "ship_id": pair["ship_id"],
            "draft_id": pair["draft_id"],
            "draft_no": pair["draft_no"],
            "formal_no": pair["formal_no"],
            "winner": winner,
            "issue": {"status": io["status"], "ok": issue_ok,
                      "error": io["json"].get("error"), "code": io["json"].get("code"), "ms": io["ms"]},
            "archive": {"status": ao["status"], "ok": archive_ok,
                        "error": ao["json"].get("error"), "code": ao["json"].get("code"), "ms": ao["ms"]},
            "formal_port_cert_nos": [r.get("cert_no") for r in formal_items],
            "draft_shadow_status": (draft_row or {}).get("status"),
            "draft_actionable": (draft_row or {}).get("actionable"),
            "draft_disabled_reason": (draft_row or {}).get("disabled_reason"),
            "violations": violations,
        })

    reconcile = checker.request("GET", "/api/certificates/reconcile")
    recon_summary = reconcile["json"].get("summary", {}) if reconcile["status"] == 200 else {}
    if int(recon_summary.get("misclassified", -1)) != 0:
        totals["invariant_violations"] += 1

    latencies.sort()
    latency_stats = {
        "min_ms": latencies[0] if latencies else 0,
        "p50_ms": round(latencies[len(latencies) // 2], 2) if latencies else 0,
        "p95_ms": round(latencies[int(len(latencies) * 0.95)], 2) if latencies else 0,
        "max_ms": latencies[-1] if latencies else 0,
    }

    p6_pass = p6 > TARGET_P6 and totals["invariant_violations"] == 0 and totals["double_success"] == 0
    report = {
        "bone": "drydock-04-正式签发作废草案闸",
        "script": "scripts/race_dd_cert_void_04.py",
        "run_id": run_id,
        "started_at": started_at,
        "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_s": elapsed_s,
        "base_url": base_url,
        "p6_target_gt": TARGET_P6,
        "p6_pairs": p6,
        "requests": 2 * p6,
        "concurrency_model": f"Barrier(2*{p6}) 同刻释放；每对 issue vs archive 打同一草案游标",
        "totals": totals,
        "latency_ms": latency_stats,
        "reconcile_summary": recon_summary,
        "p6_pass": p6_pass,
        "pairs": pair_reports,
    }

    ART_DIR.mkdir(parents=True, exist_ok=True)
    report_path = ART_DIR / f"race_report_{run_id}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (ART_DIR / "race_report_latest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    log(f"issue 胜 {totals['issue_wins']} / archive 胜 {totals['archive_wins']}；"
        f"双成功 {totals['double_success']}；双失败 {totals['double_failure']}；"
        f"拒因不可读 {totals['unreadable_refusal']}；违例对 {totals['invariant_violations']}")
    log(f"延迟 {latency_stats}；对账 summary={recon_summary}")
    log(f"报告写入 {report_path}")
    verdict = "PASS" if p6_pass else "FAIL"
    log(f"RACE_DD_CERT_VOID_04 p6_pairs={p6} requests={2 * p6} "
        f"double_success={totals['double_success']} invariant_violations={totals['invariant_violations']} "
        f"P6_TARGET>{TARGET_P6}={p6 > TARGET_P6} => {verdict}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="race_dd_cert_void_04 并发双请求压迫")
    parser.add_argument("--base-url", default="http://127.0.0.1:12923")
    parser.add_argument("--p6", type=int, default=120)
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args()
    run_id = args.run_id or datetime.now().strftime("%Y%m%d-%H%M%S-") + "".join(
        random.choice(string.hexdigits.lower()[:16]) for _ in range(6))
    try:
        report = run_race(args.base_url, args.p6, run_id)
    except Exception as exc:  # noqa: BLE001
        log(f"RACE_DD_CERT_VOID_04 FATAL {type(exc).__name__}: {exc}")
        return 2
    return 0 if report["p6_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())

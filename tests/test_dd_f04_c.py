"""争用失败测丙（dd_f04_c）：正式签发与草案归档同刻并发，禁止双成.

骨签：drydock-04-正式签发作废草案闸
硬推理：签发与归档若各自读-改-写而无游标条件拆写/闸键串行，
        会出现「签发成功 + 归档成功」双成，列表态互顶。

本文件用真实线程 + 真实 SQLite（每线程独立连接）制造同刻争用：
- C1：同一草案，issue vs archive 屏障对齐并发，20 轮；
- C2：同一草案，两个 issue 并发（不同正式证号），10 轮；
- C3：HTTP 双请求经 TestClient 串行等价性兜底（脚本 race_dd_cert_void_04
      在真实 uvicorn 上做 P6>110 双请求压迫，本文件钉事务核心不变量）。

每轮必须满足：恰好一方成功；败方收到可读拒因；库内终态唯一且与胜方一致；
闸键快照与正式证数量守恒。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dd04_support import Lab  # noqa: E402

READABLE_KEYWORDS = ("闸", "草案", "拆分", "作废", "归档", "替代", "占用", "已", "锁")


def _new_draft(lab: Lab, tag: str) -> tuple[int, int, str]:
    registry = lab.service("services.ship_registry")
    seaworth = lab.service("services.seaworth_cert")
    ship = registry.create_ship(
        {
            "imo_code": f"DD04C{tag.zfill(5)}",
            "ship_name": f"争用船-{tag}",
            "ship_type": "散货船",
            "gross_tonnage": 30000.0,
            "flag_state": "中国",
        },
        "dispatcher",
    )
    sid = int(ship["id"])
    cert_no = f"SWC-DD04C-{tag}-DR"
    draft = seaworth.create_draft({"ship_id": sid, "cert_no": cert_no}, "dispatcher")
    return sid, int(draft["id"]), cert_no


def _db_counts(lab: Lab, sid: int, did: int) -> dict[str, int | str | None]:
    db = lab.db
    with db.connect() as conn:
        gate_n = db.fetch_one(
            conn, "SELECT COUNT(*) AS n FROM cert_gate_snapshots WHERE ship_id=?", (sid,)
        )["n"]
        formal_n = db.fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM seaworth_certificates WHERE ship_id=? AND status='正式'",
            (sid,),
        )["n"]
        active_draft_n = db.fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM seaworth_certificates WHERE ship_id=? AND status='草案'",
            (sid,),
        )["n"]
        drow = db.fetch_one(
            conn, "SELECT status, void_reason FROM seaworth_certificates WHERE id=?", (did,)
        )
    return {
        "gate": int(gate_n),
        "formal": int(formal_n),
        "active_draft": int(active_draft_n),
        "draft_status": drow["status"] if drow else None,
        "draft_reason": drow["void_reason"] if drow else None,
    }


def _run_pair(lab: Lab, tag: str, mode: str) -> dict:
    """跑一轮同刻双请求（service 层线程），返回裁决记录。"""
    sid, did, draft_no = _new_draft(lab, tag)
    seaworth = lab.service("services.seaworth_cert")
    barrier = threading.Barrier(2)
    outcomes: dict[str, dict] = {}

    def do_issue(label: str, formal_no: str) -> None:
        barrier.wait()
        try:
            row = seaworth.issue_formal_from_draft(did, formal_no, "dispatcher")
            outcomes[label] = {"ok": True, "status": row.get("status"), "gate_key": row.get("gate_key")}
        except Exception as exc:  # noqa: BLE001 - 争用败方必须落异常
            outcomes[label] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def do_archive(label: str) -> None:
        barrier.wait()
        try:
            row = seaworth.archive_draft(did, "dispatcher", "race-archive-04")
            outcomes[label] = {"ok": True, "status": row.get("status")}
        except Exception as exc:  # noqa: BLE001
            outcomes[label] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    threads: list[threading.Thread] = []
    if mode == "issue_vs_archive":
        threads = [
            threading.Thread(target=do_issue, args=("issue", f"SWC-DD04C-{tag}-FM")),
            threading.Thread(target=do_archive, args=("archive",)),
        ]
    else:  # issue_vs_issue
        threads = [
            threading.Thread(target=do_issue, args=("issue_a", f"SWC-DD04C-{tag}-FM-A")),
            threading.Thread(target=do_issue, args=("issue_b", f"SWC-DD04C-{tag}-FM-B")),
        ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
        assert not t.is_alive(), "争用线程超时未结束（可能死锁）"

    counts = _db_counts(lab, sid, did)
    return {"mode": mode, "sid": sid, "did": did, "draft_no": draft_no, "outcomes": outcomes, "counts": counts}


def _assert_single_winner(record: dict, winner_key: str, loser_key: str) -> None:
    outcomes = record["outcomes"]
    assert winner_key in outcomes and loser_key in outcomes, f"两个请求都应有结局: {outcomes}"
    winner, loser = outcomes[winner_key], outcomes[loser_key]
    assert winner["ok"] is True, f"胜方应成功: {winner}"
    assert loser["ok"] is False, f"争用双成！败方也成功了: {loser}（record={record}）"
    err = loser.get("error", "")
    assert any(k in err for k in READABLE_KEYWORDS), f"败方拒因不可读: {err}"

    counts = record["counts"]
    assert counts["active_draft"] == 0, f"同船不得残留活动草案游标: {counts}"
    assert counts["draft_status"] in ("作废", "已归档"), f"草案终态非法: {counts}"


def test_c01_issue_vs_archive_concurrent_never_double_success() -> None:
    """甲类争用：签发与归档同刻，20 轮全部恰好一成一败，库内守恒。"""
    lab = Lab(prefix="dd04-c01-")
    try:
        for i in range(20):
            tag = f"IA{i:03d}"
            record = _run_pair(lab, tag, "issue_vs_archive")
            outcomes = record["outcomes"]
            issue_ok = outcomes.get("issue", {}).get("ok")
            archive_ok = outcomes.get("archive", {}).get("ok")
            assert not (issue_ok and archive_ok), f"第 {i} 轮签发/归档双成: {record}"
            assert issue_ok or archive_ok, f"第 {i} 轮双败（不应发生）: {record}"
            if issue_ok:
                _assert_single_winner(record, "issue", "archive")
                assert record["counts"]["formal"] == 1, f"签发胜则恰好 1 张正式证: {record['counts']}"
                assert record["counts"]["gate"] == 1, f"签发胜则恰好 1 条闸键快照: {record['counts']}"
                assert record["counts"]["draft_status"] == "作废"
            else:
                _assert_single_winner(record, "archive", "issue")
                assert record["counts"]["formal"] == 0, f"归档胜则不得长出正式证: {record['counts']}"
                assert record["counts"]["gate"] == 0, f"归档胜则不得写闸键: {record['counts']}"
                assert record["counts"]["draft_status"] == "已归档"
    finally:
        lab.close()


def test_c02_two_concurrent_issues_same_draft_single_formal() -> None:
    """同类争用：同一草案两个签发同刻，只能有一个正式证/一条闸键。"""
    lab = Lab(prefix="dd04-c02-")
    try:
        for i in range(10):
            record = _run_pair(lab, f"II{i:03d}", "issue_vs_issue")
            outcomes = record["outcomes"]
            oks = [k for k, v in outcomes.items() if v.get("ok")]
            assert len(oks) == 1, f"第 {i} 轮并发签发成功数={len(oks)}（必须恰 1）: {record}"
            loser_key = "issue_b" if oks[0] == "issue_a" else "issue_a"
            loser = outcomes[loser_key]
            assert not loser["ok"]
            assert any(k in loser.get("error", "") for k in READABLE_KEYWORDS), loser
            counts = record["counts"]
            assert counts["formal"] == 1, f"并发签发后正式证数量必须为 1: {counts}"
            assert counts["gate"] == 1, f"闸键快照必须唯一: {counts}"
            assert counts["active_draft"] == 0
            assert counts["draft_status"] == "作废"
    finally:
        lab.close()


def test_c03_http_issue_then_archive_on_stale_client_is_refused() -> None:
    """HTTP 契约兜底：先签发成功，陈旧客户端再归档同一草案 → 4xx 可读拒因，状态不互顶。"""
    lab = Lab(prefix="dd04-c03-")
    try:
        lab.login()
        sid, did, _no = _new_draft(lab, "HTTP01")
        issue = lab.post(f"/api/certificates/draft/{did}/issue", {"cert_no": "SWC-DD04C-HTTP01-FM"})
        assert issue.status_code == 200, issue.text
        archive = lab.post(f"/api/certificates/draft/{did}/archive", {"reason": "陈旧列表态归档"})
        assert 400 <= archive.status_code < 500, archive.text
        assert "闸" in archive.json().get("error", "") or "拆分" in archive.json().get("error", "")
        shadows = lab.certs("/api/certificates/draft-archive", sid)
        row = next(r for r in shadows if int(r["id"]) == did)
        assert row["status"] == "作废" and row["actionable"] is False
        formal = lab.certs("/api/certificates/formal", sid)
        assert len(formal) == 1 and formal[0]["cert_no"] == "SWC-DD04C-HTTP01-FM"
    finally:
        lab.close()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))

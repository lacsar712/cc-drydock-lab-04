"""失败测乙（dd_f04_b）：对账把草案影误标正式齐套 → 假绿，必须先红后绿.

假绿切口分属三个模块，各自独立校验，禁止靠 defect_triage 一处校验单点救齐三红：
1. services.cert_reconcile（seaworth_cert 轨道）：草案影指纹不得计入正式齐套；
2. services.ship_registry：船名册/适航概览只读独占正式证集合，草案船不得报齐套；
3. services.exit_survey：贯验 checklist 的 cert_ready 改读闸键正式口。
4. services.defect_triage：缺陷分级/确认不触碰证闸，不能翻转上述三处结论。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dd04_support import Lab  # noqa: E402

BONE = "drydock-04-正式签发作废草案闸"


def _make_draft_only_ship(lab: Lab, tag: str) -> tuple[int, int, str]:
    """经 service 造一艘「只有草案影、没有正式证」的船 + 草案，返回 (sid, did, cert_no)."""
    ship_registry = lab.service("services.ship_registry")
    seaworth = lab.service("services.seaworth_cert")
    ship = ship_registry.create_ship(
        {
            "imo_code": f"DD04B{tag.zfill(4)}",
            "ship_name": f"假绿船-{tag}",
            "ship_type": "散货船",
            "gross_tonnage": 12000.0,
            "flag_state": "中国",
            "dock_status": "适航待证",
        },
        "dispatcher",
    )
    sid = int(ship["id"])
    cert_no = f"SWC-DD04B-{tag}-DR"
    draft = seaworth.create_draft(
        {"ship_id": sid, "cert_no": cert_no, "cert_kind": "适航", "remarks": "乙夹具：草案影"},
        "dispatcher",
    )
    return sid, int(draft["id"]), cert_no


def test_b01_seaworth_reconcile_must_not_count_draft_shadow_as_formal() -> None:
    """seaworth_cert 切口：影子对账对纯草案船必须判 formal_ready=False 且 misclassified=0。"""
    lab = Lab(prefix="dd04-b01-")
    try:
        lab.login()
        sid, did, cert_no = _make_draft_only_ship(lab, "01")

        reconcile = lab.service("services.cert_reconcile")
        report = reconcile.shadow_reconcile()
        assert report["bone"].startswith("drydock-04"), report
        rows = [s for s in report["ships"] if int(s["ship_id"]) == sid]
        assert len(rows) == 1
        row = rows[0]
        assert row["formal_ready"] is False, "只有草案影时绝不能判正式齐套（假绿）"
        assert row["draft_only"] is True
        assert row["gate_key"] is None
        assert row["formal_cert_no"] is None
        assert row["shadow_count"] >= 1
        assert row["shadow_fingerprint"], "草案旁路指纹集必须可联查"
        for shadow in row["shadows"]:
            assert shadow["track"] == "draft-shadow"
            assert shadow["counts_as_formal"] is False, "草案影不得标记为正式"
        assert report["summary"]["misclassified"] == 0

        # 独占正式口为空；影口可见且带指纹
        assert lab.certs("/api/certificates/formal", sid) == []
        shadows = lab.certs("/api/certificates/draft-archive", sid)
        assert any(r["cert_no"] == cert_no and r["actionable"] is True for r in shadows)

        # 正式签发落闸后，同一对账才转真绿；原草案转为作废影，仍不计正式
        seaworth = lab.service("services.seaworth_cert")
        formal_no = f"SWC-DD04B-01-FM"
        formal = seaworth.issue_formal_from_draft(did, formal_no, "dispatcher")
        assert formal["status"] == "正式"

        report2 = reconcile.shadow_reconcile(sid)
        row2 = report2["ships"][0]
        assert row2["formal_ready"] is True, "闸键正式证落位后才允许齐套"
        assert row2["formal_cert_no"] == formal_no
        assert row2["gate_key"].startswith("drydock-04-GATE-")
        consumed = [s for s in row2["shadows"] if s["cert_no"] == cert_no]
        assert consumed and consumed[0]["status"] == "作废"
        assert all(s["counts_as_formal"] is False for s in row2["shadows"])
        assert report2["summary"]["misclassified"] == 0

        # HTTP 对账口同样可读
        resp = lab.get(f"/api/certificates/reconcile?ship_id={sid}")
        assert resp.status_code == 200, resp.text
        assert resp.json()["ships"][0]["formal_ready"] is True
    finally:
        lab.close()


def test_b02_ship_registry_list_reads_exclusive_formal_track() -> None:
    """ship_registry 切口：船名册行内正式证号/闸键来自独占正式集合，草案船不得报齐套。"""
    lab = Lab(prefix="dd04-b02-")
    try:
        lab.login()
        sid, did, cert_no = _make_draft_only_ship(lab, "02")
        registry = lab.service("services.ship_registry")

        readiness = registry.ship_cert_readiness(sid)
        assert readiness["formal_ready"] is False
        assert readiness["formal_cert_no"] in (None, "")
        assert readiness["gate_key"] in (None, "")
        assert readiness.get("reason"), "船名册必须给出可读的适航对照结论"

        ships = registry.list_ships()
        row = next(s for s in ships if int(s["id"]) == sid)
        assert row.get("formal_cert_no") in (None, ""), "船名册不得用草案证号冒充正式证号"
        assert row.get("cert_gate_key") in (None, "")

        # HTTP 船名册与单船适航概览同口径
        resp = lab.get("/api/ships")
        http_row = next(s for s in resp.json()["items"] if int(s["id"]) == sid)
        assert http_row.get("formal_cert_no") in (None, "")
        ready_resp = lab.get(f"/api/ships/{sid}/cert-readiness")
        assert ready_resp.status_code == 200, ready_resp.text
        assert ready_resp.json()["formal_ready"] is False

        # 签发后船名册改挂正式证号与闸键（列表只挂一侧）
        seaworth = lab.service("services.seaworth_cert")
        formal_no = "SWC-DD04B-02-FM"
        seaworth.issue_formal_from_draft(did, formal_no, "dispatcher")
        ships2 = registry.list_ships()
        row2 = next(s for s in ships2 if int(s["id"]) == sid)
        assert row2["formal_cert_no"] == formal_no
        assert str(row2["cert_gate_key"]).startswith("drydock-04-GATE-")
        assert registry.ship_cert_readiness(sid)["formal_ready"] is True
    finally:
        lab.close()


def test_b03_exit_survey_cert_ready_uses_gate_port_not_draft_shadow() -> None:
    """exit_survey 切口：贯验 checklist.cert_ready 必须读闸键正式口。"""
    lab = Lab(prefix="dd04-b03-")
    try:
        lab.login()
        sid, did, cert_no = _make_draft_only_ship(lab, "03")
        survey_mod = lab.service("services.exit_survey")

        # 04 切口：贯验侧新增的适航对照读口必须挂正式独占轨道并带闸键
        cert_view = survey_mod.cert_readiness(sid)
        assert cert_view["port"] == "formal-exclusive"
        assert cert_view["cert_ready"] is False
        assert cert_view.get("gate_key") in (None, "")

        checklist = survey_mod.build_checklist(sid)
        assert checklist["cert_ready"] is False, "纯草案影不得让贯验 checklist  cert_ready 变真"

        survey = survey_mod.create_survey(
            {"ship_id": sid, "survey_no": "EX-DD04B-03", "remarks": "乙夹具贯验"},
            "dispatcher",
        )
        import json

        stored = json.loads(survey["checklist_json"])
        assert stored["cert_ready"] is False
        assert survey["gate_clearance"] == "未放行"

        # 签发落闸后重算 checklist 才翻真
        seaworth = lab.service("services.seaworth_cert")
        seaworth.issue_formal_from_draft(did, "SWC-DD04B-03-FM", "dispatcher")
        checklist2 = survey_mod.build_checklist(sid)
        assert checklist2["cert_ready"] is True, "闸键正式证落位后 cert_ready 才允许为真"
        cert_view2 = survey_mod.cert_readiness(sid)
        assert cert_view2["cert_ready"] is True
        assert str(cert_view2.get("gate_key", "")).startswith("drydock-04-GATE-")

        # HTTP 建贯验单会固化新 checklist
        resp = lab.post("/api/surveys", {"ship_id": sid, "survey_no": "EX-DD04B-03B"})
        assert resp.status_code == 201, resp.text
        stored2 = json.loads(resp.json()["item"]["checklist_json"])
        assert stored2["cert_ready"] is True
    finally:
        lab.close()


def test_b04_defect_triage_check_cannot_single_point_rescue_three_reds() -> None:
    """defect_triage 独立性：缺陷分级+确认不得写证闸，三处适航结论保持假绿为红。"""
    lab = Lab(prefix="dd04-b04-")
    try:
        lab.login()
        sid, _did, _cert_no = _make_draft_only_ship(lab, "04")

        defect_mod = lab.service("services.defect_triage")
        gate_mod = lab.service("services.cert_reconcile")
        registry = lab.service("services.ship_registry")
        survey_mod = lab.service("services.exit_survey")
        import db

        defect = defect_mod.grade_defect(
            {
                "ship_id": sid,
                "defect_code": "DEF-DD04B-04",
                "location": "甲板",
                "grade": "A",
                "description": "乙夹具：缺陷校验不得救齐证闸",
            },
            "dispatcher",
        )
        defect_mod.confirm_defect(int(defect["id"]), "dispatcher")

        # 缺陷模块没有产生任何闸键快照 / 正式证
        with db.connect() as conn:
            gate_n = db.fetch_one(conn, "SELECT COUNT(*) AS n FROM cert_gate_snapshots WHERE ship_id=?", (sid,))
            formal_n = db.fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM seaworth_certificates WHERE ship_id=? AND status='正式'",
                (sid,),
            )
        assert int(gate_n["n"]) == 0
        assert int(formal_n["n"]) == 0

        # 三处模块结论依旧「未齐套」——单点缺陷校验救不齐三红
        report = gate_mod.shadow_reconcile(sid)
        assert report["ships"][0]["formal_ready"] is False
        assert registry.ship_cert_readiness(sid)["formal_ready"] is False
        assert survey_mod.build_checklist(sid)["cert_ready"] is False

        # 缺陷数据本身确实落库（证明不是缺陷路径没跑）
        defects = defect_mod.list_defects(sid)
        assert any(d["defect_code"] == "DEF-DD04B-04" and d["status"] == "已确认" for d in defects)
    finally:
        lab.close()


def test_b05_hengyue_reconcile_after_issue_is_green_without_merge_fake() -> None:
    """恒岳正式签发后对账：正式轨真绿，草案/旧证影全部指纹留痕但不冒充正式。"""
    lab = Lab(prefix="dd04-b05-")
    try:
        lab.login()
        hy = lab.ship_by_name("恒岳粮运")
        sid = int(hy["id"])
        shadows = lab.certs("/api/certificates/draft-archive", sid)
        draft = next(r for r in shadows if r["cert_no"] == "SWC-2026-044-DR")
        resp = lab.post(
            f"/api/certificates/draft/{int(draft['id'])}/issue",
            {"cert_no": "SWC-2026-044-FM"},
        )
        assert resp.status_code == 200, resp.text

        report = lab.get(f"/api/certificates/reconcile?ship_id={sid}").json()
        assert report["bone"] == BONE
        row = report["ships"][0]
        assert row["formal_ready"] is True
        assert row["formal_cert_no"] == "SWC-2026-044-FM"
        assert row["shadow_fingerprint"]
        shadow_nos = {s["cert_no"]: s for s in row["shadows"]}
        assert "SWC-2026-044-DR" in shadow_nos
        assert shadow_nos["SWC-2026-044-DR"]["counts_as_formal"] is False
        assert "SWC-2025-901-FM" in shadow_nos
        assert shadow_nos["SWC-2025-901-FM"]["status"] == "作废"
        assert report["summary"]["misclassified"] == 0
    finally:
        lab.close()

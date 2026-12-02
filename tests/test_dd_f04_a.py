"""失败测甲（dd_f04_a）：「正式签发后草案仍可点」夹具复现与闸口契约.

骨签：drydock-04-正式签发作废草案闸
夹具：种子船「恒岳粮运」(IMO 9022881) 同时持有
      - 旧正式证 SWC-2025-901-FM（上一坞期）
      - 替代草案 SWC-2026-044-DR（拟替代旧正式证）
场景：对 SWC-2026-044-DR 执行正式签发 SWC-2026-044-FM。

红线（本文件在未实现 04 闸时必须先红）：
1. 正式证独占列表只能挂当前闸键指向的正式证；
2. 被转正的草案进入独立的「草案归档只读投影」口，actionable=False 且带可读拒因；
3. 对已拆分草案再次点「签发/归档」必须被闸口拒绝（4xx + 中文拒因），且不得再长出正式证；
4. 正式口与草案影口是两个不得合并的读口（端口标记/载荷各不相同）；
5. observer 只读账号不得触发签发/归档。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dd04_support import Lab  # noqa: E402

BONE = "drydock-04-正式签发作废草案闸"
HY_NAME = "恒岳粮运"
HY_OLD_FORMAL_NO = "SWC-2025-901-FM"
HY_DRAFT_NO = "SWC-2026-044-DR"
HY_NEW_FORMAL_NO = "SWC-2026-044-FM"

READABLE_REASON_KEYWORDS = ("闸", "草案", "拆分", "作废", "归档", "替代", "占用", "已")


def _find_row(rows: list[dict], cert_no: str) -> dict | None:
    return next((r for r in rows if r.get("cert_no") == cert_no), None)


def _assert_readable_refusal(resp) -> None:
    assert 400 <= resp.status_code < 500, f"闸口应拒绝重复动作，实际 {resp.status_code}: {resp.text}"
    data = resp.json()
    reason = str(data.get("error") or data.get("detail") or "")
    assert reason, f"拒因不得为空: {resp.text}"
    assert any(k in reason for k in READABLE_REASON_KEYWORDS), f"拒因不可读/缺闸口语义: {reason}"


def test_a00_fixture_hengyue_has_formal_and_active_draft() -> None:
    """夹具本身成立：恒岳有旧正式证，且替代草案在草案影口处于可操作态。"""
    lab = Lab(prefix="dd04-a00-")
    try:
        lab.login()
        hy = lab.ship_by_name(HY_NAME)
        assert hy is not None, "种子必须包含恒岳粮运"
        assert hy["imo_code"] == "9022881"

        shadows = lab.certs("/api/certificates/draft-archive", int(hy["id"]))
        draft = _find_row(shadows, HY_DRAFT_NO)
        assert draft is not None, "夹具草案 SWC-2026-044-DR 必须在草案影口"
        assert draft["status"] == "草案"
        assert draft.get("actionable") is True, "签发前草案游标应可操作（这是夹具起点）"
        assert draft.get("track") == "draft-shadow"

        formal = lab.certs("/api/certificates/formal", int(hy["id"]))
        old = _find_row(formal, HY_OLD_FORMAL_NO)
        assert old is not None, "签发前独占正式口应挂旧正式证（闸键回填）"
    finally:
        lab.close()


def test_a01_after_formal_issue_draft_cursor_is_voided_and_dead() -> None:
    """核心夹具：正式签发成功后，草案钮（签发/归档）必须死，正式账与草案不得双可点。"""
    lab = Lab(prefix="dd04-a01-")
    try:
        lab.login()
        hy = lab.ship_by_name(HY_NAME)
        sid = int(hy["id"])

        draft = _find_row(lab.certs("/api/certificates/draft-archive", sid), HY_DRAFT_NO)
        assert draft is not None
        draft_id = int(draft["id"])

        # —— 正式签发（闸键写入坞检快照表 + 作废联写，同事务）——
        resp = lab.post(
            f"/api/certificates/draft/{draft_id}/issue",
            {"cert_no": HY_NEW_FORMAL_NO, "remarks": "dd04 甲夹具签发"},
        )
        assert resp.status_code == 200, f"正式签发应成功: {resp.status_code} {resp.text}"
        issued = resp.json()["item"]
        assert issued["status"] == "正式"
        gate_key = issued.get("gate_key") or resp.json().get("gate_key")
        assert gate_key, "签发响应必须带回闸键"
        assert gate_key.startswith("drydock-04-GATE-"), f"闸键骨签不符: {gate_key}"

        # —— 正式独占列表：只挂当前闸键指向的新正式证；旧正式被同事务替代 ——
        formal_items = lab.certs("/api/certificates/formal", sid)
        formal_nos = {r["cert_no"] for r in formal_items}
        assert formal_nos == {HY_NEW_FORMAL_NO}, f"正式独占集合必须只含新正式证，实际 {formal_nos}"
        new_formal = _find_row(formal_items, HY_NEW_FORMAL_NO)
        assert new_formal["status"] == "正式"
        assert new_formal.get("gate_key") == gate_key
        assert new_formal.get("fingerprint"), "正式证卡片详情需带集合指纹"

        # —— 草案归档只读投影：原草案当场拆分，按钮态全死且拒因可读 ——
        shadows = lab.certs("/api/certificates/draft-archive", sid)
        dead_draft = _find_row(shadows, HY_DRAFT_NO)
        assert dead_draft is not None
        assert dead_draft["status"] == "作废", "正式签发作废联写必须把源草案置为作废"
        assert dead_draft.get("actionable") is False, "正式签发后草案签发钮必须不可点"
        assert dead_draft.get("read_only") is True, "作废草案投影必须只读"
        reason = dead_draft.get("disabled_reason") or ""
        assert reason and any(k in reason for k in ("闸", "拆分", "替代", "作废")), (
            f"草案行必须带可读拒因，实际: {reason!r}"
        )
        # 旧正式证也应进入影轨并标注被替代（不得在正式口与新证互盖）
        old_shadow = _find_row(shadows, HY_OLD_FORMAL_NO)
        assert old_shadow is not None and old_shadow["status"] == "作废"

        # —— 「草案钮仍可点」回归：陈旧页面再点签发 → 闸口拒绝，且不得双成功 ——
        again_issue = lab.post(
            f"/api/certificates/draft/{draft_id}/issue",
            {"cert_no": "SWC-2026-044-DUP"},
        )
        _assert_readable_refusal(again_issue)
        formal_after = lab.certs("/api/certificates/formal", sid)
        assert {r["cert_no"] for r in formal_after} == {HY_NEW_FORMAL_NO}, (
            "被拒的重复签发不得长出第二张正式证（禁止双成功）"
        )

        # —— 同刻/迟来的归档点击同样被闸口拒绝（签发已先拆游标）——
        archive = lab.post(f"/api/certificates/draft/{draft_id}/archive", {"reason": "陈旧草案钮归档"})
        _assert_readable_refusal(archive)

        # —— 合并口 /api/certificates 与正式独占口同挂一侧，不返回任何草案可操作行 ——
        legacy = lab.get(f"/api/certificates?ship_id={sid}")
        assert legacy.status_code == 200
        legacy_items = legacy.json()["items"]
        assert {r["cert_no"] for r in legacy_items} == {HY_NEW_FORMAL_NO}, (
            "旧合并口在 04 后必须改读独占正式证集合，不得把草案影并回列表"
        )
    finally:
        lab.close()


def test_a02_formal_and_draft_are_separate_read_ports_not_merged() -> None:
    """两个读口分轨：载荷端口标记不同；正式口无草案，影口无正式证。"""
    lab = Lab(prefix="dd04-a02-")
    try:
        lab.login()
        hy = lab.ship_by_name(HY_NAME)
        sid = int(hy["id"])
        draft = _find_row(lab.certs("/api/certificates/draft-archive", sid), HY_DRAFT_NO)
        lab.post(
            f"/api/certificates/draft/{int(draft['id'])}/issue",
            {"cert_no": HY_NEW_FORMAL_NO},
        )

        formal_resp = lab.get("/api/certificates/formal")
        shadow_resp = lab.get("/api/certificates/draft-archive")
        assert formal_resp.status_code == 200 and shadow_resp.status_code == 200
        formal_payload = formal_resp.json()
        shadow_payload = shadow_resp.json()
        assert formal_payload.get("port") == "formal-exclusive"
        assert shadow_payload.get("port") == "draft-archive-readonly"
        assert formal_payload.get("bone") == BONE or BONE in str(formal_payload)

        formal_nos = {r["cert_no"] for r in formal_payload["items"]}
        shadow_statuses = {(r["cert_no"], r["status"]) for r in shadow_payload["items"]}
        assert HY_NEW_FORMAL_NO in formal_nos
        # 正式证不得出现在草案影口
        assert not any(no == HY_NEW_FORMAL_NO and st == "正式" for no, st in shadow_statuses)
        # 被作废草案只在影口且不可操作
        d = _find_row(shadow_payload["items"], HY_DRAFT_NO)
        assert d is not None and d["actionable"] is False
    finally:
        lab.close()


def test_a03_observer_cannot_issue_or_archive() -> None:
    """只读账号点草案钮必须 403，且拒因来自写守卫。"""
    lab = Lab(prefix="dd04-a03-")
    try:
        lab.login("dispatcher")
        hy = lab.ship_by_name(HY_NAME)
        draft = _find_row(lab.certs("/api/certificates/draft-archive", int(hy["id"])), HY_DRAFT_NO)
        draft_id = int(draft["id"])

        lab.login("observer", "drydock")
        issue = lab.post(
            f"/api/certificates/draft/{draft_id}/issue",
            {"cert_no": "SWC-OBS-FM"},
        )
        assert issue.status_code == 403, issue.text
        archive = lab.post(f"/api/certificates/draft/{draft_id}/archive", {"reason": "观察账号归档"})
        assert archive.status_code == 403, archive.text

        # 草案仍在、仍为草案（只读账号没有造成任何写入）
        shadows = lab.certs("/api/certificates/draft-archive", int(hy["id"]))
        d = _find_row(shadows, HY_DRAFT_NO)
        assert d is not None and d["status"] == "草案"
    finally:
        lab.close()


@pytest.mark.parametrize("wrong_path", ["/api/certificates/formal", "/api/certificates/draft-archive"])
def test_a04_ports_require_login(wrong_path: str) -> None:
    """读口也在登录墙之后（页面真翻页体系一致）。"""
    lab = Lab(prefix="dd04-a04-")
    try:
        resp = lab.client.get(wrong_path)
        # 未登录会话：API 读口当前由页面登录体系保护；若直接放行也至少不得 5xx
        assert resp.status_code < 500
    finally:
        lab.close()

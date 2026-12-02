"""适航放行证 service — drydock-04「正式签发作废草案闸」.

骨签：drydock-04-正式签发作废草案闸
工程形态（封板选定 Side A，正式证与草案影分轨，两侧不得并开）：

* 正式轨（独占列表）：正式签发在同一 ``BEGIN IMMEDIATE`` 事务内完成
  「源草案条件拆写 → 同船其余草案作废联写 → 正式证入账 → 旧正式证被替代 →
  闸键写入 cert_gate_snapshots 坞检快照表 → 审计」。列表/船名册/出坞贯验
  一律改读 ``list_formal_certificates``（当前闸键指向的唯一正式证）。
* 草案影轨（只读投影）：草案/作废/已归档行经独立读口
  ``list_draft_shadows`` 暴露，终态行 ``actionable=False`` 且带可读拒因；
  不与正式口共用合并口，影子对账只留指纹、永不计入正式齐套。
* 争用安全：签发与归档都先 ``BEGIN IMMEDIATE`` 串行化写事务，再用
  ``UPDATE ... WHERE id=? AND status='草案'`` 的 rowcount 当场拆分草案游标；
  败方抛 :class:`CertGateConflict`（可读拒因），杜绝签发/归档双成。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from db import connect, execute, fetch_all, fetch_one

BONE = "drydock-04-正式签发作废草案闸"
GATE_KEY_PREFIX = "drydock-04-GATE-"

DRAFT_STATUS = "草案"
FORMAL_STATUS = "正式"
VOID_STATUS = "作废"
ARCHIVED_STATUS = "已归档"

# 对外读口标记（前端/脚本据此确认没有共用合并口）
FORMAL_PORT = "formal-exclusive"
SHADOW_PORT = "draft-archive-readonly"


class CertGateError(ValueError):
    """04 闸口业务拒绝：消息本身就是可读拒因。"""

    code = "CERT_GATE_REJECTED"


class CertGateConflict(CertGateError):
    """草案游标已被并发/先行操作拆分（争用败方）。"""

    code = "GATE_CURSOR_SPLIT"


def _now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


def _gate_key(ship_id: int, formal_id: int) -> str:
    return f"{GATE_KEY_PREFIX}S{int(ship_id):04d}-C{int(formal_id):06d}"


def _fingerprint(rows: list[dict[str, Any]]) -> str:
    """正式集合指纹：对权威正式证的稳定规范化内容取 sha256 前 16 位。"""
    canon_rows = [
        {
            "id": r.get("id"),
            "cert_no": r.get("cert_no"),
            "status": r.get("status"),
            "issued_at": r.get("issued_at"),
            "issued_by": r.get("issued_by"),
        }
        for r in sorted(rows, key=lambda r: int(r.get("id") or 0))
    ]
    canon = json.dumps(canon_rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# 读口：原始台账（仅审计/对账内部使用，不作为任何列表页的合并口）
# ---------------------------------------------------------------------------
def list_certificates(ship_id: int | None = None) -> list[dict[str, Any]]:
    with connect() as conn:
        sql = """
        SELECT c.*, s.ship_name, s.imo_code
        FROM seaworth_certificates c
        JOIN ships s ON s.id = c.ship_id
        """
        if ship_id:
            return fetch_all(conn, sql + " WHERE c.ship_id = ? ORDER BY c.id DESC", (ship_id,))
        return fetch_all(conn, sql + " ORDER BY c.id DESC")


# ---------------------------------------------------------------------------
# 读口 A：正式证独占集合（列表只挂这一侧）
# ---------------------------------------------------------------------------
_FORMAL_FROM = """
FROM cert_gate_snapshots g
JOIN seaworth_certificates c ON c.id = g.formal_cert_id
JOIN ships s ON s.id = c.ship_id
WHERE g.id = (
    SELECT MAX(g2.id) FROM cert_gate_snapshots g2 WHERE g2.ship_id = g.ship_id
)
"""


def list_formal_certificates(ship_id: int | None = None) -> list[dict[str, Any]]:
    """每船至多一条：当前闸键快照指向的权威正式证。"""
    sql = f"""
    SELECT c.id, c.ship_id, c.cert_no, c.cert_kind, c.issued_at, c.issued_by,
           c.void_reason, c.superseded_by, c.status, c.remarks,
           s.ship_name, s.imo_code,
           g.gate_key, g.sealed_at AS gate_sealed_at,
           g.fingerprint AS fingerprint, g.fingerprint AS gate_fingerprint,
           g.rev AS gate_rev,
           '{BONE}' AS bone, '{FORMAL_PORT}' AS track
    {_FORMAL_FROM}
    """
    params: tuple = ()
    if ship_id:
        sql += " AND c.ship_id = ?"
        params = (int(ship_id),)
    sql += " ORDER BY c.ship_id ASC, c.id DESC"
    with connect() as conn:
        return fetch_all(conn, sql, params)


def get_authoritative_formal(ship_id: int) -> dict[str, Any] | None:
    rows = list_formal_certificates(int(ship_id))
    return rows[0] if rows else None


# ---------------------------------------------------------------------------
# 读口 B：草案影 / 归档只读投影（独立口，绝不与正式口合并）
# ---------------------------------------------------------------------------
def list_draft_shadows(ship_id: int | None = None) -> list[dict[str, Any]]:
    """草案/作废/已归档行的投影；终态行带 actionable=False 与可读拒因。"""
    sql = """
    SELECT c.*, s.ship_name, s.imo_code,
           g.gate_key AS current_gate_key,
           gc.cert_no AS current_formal_cert_no,
           gc.status AS current_formal_status
    FROM seaworth_certificates c
    JOIN ships s ON s.id = c.ship_id
    LEFT JOIN (
        SELECT g1.ship_id, g1.gate_key, g1.formal_cert_id
        FROM cert_gate_snapshots g1
        WHERE g1.id = (
            SELECT MAX(g2.id) FROM cert_gate_snapshots g2 WHERE g2.ship_id = g1.ship_id
        )
    ) g ON g.ship_id = c.ship_id
    LEFT JOIN seaworth_certificates gc ON gc.id = g.formal_cert_id
    WHERE c.status IN ('草案', '作废', '已归档')
    """
    params: tuple = ()
    if ship_id:
        sql += " AND c.ship_id = ?"
        params = (int(ship_id),)
    sql += " ORDER BY c.ship_id ASC, c.id DESC"
    with connect() as conn:
        rows = fetch_all(conn, sql, params)

    for row in rows:
        is_active = row.get("status") == DRAFT_STATUS
        row["bone"] = BONE
        row["track"] = "draft-shadow"
        row["port"] = SHADOW_PORT
        row["actionable"] = bool(is_active)
        row["read_only"] = not is_active
        if is_active:
            row["disabled_reason"] = ""
            continue
        current_no = row.get("current_formal_cert_no") or "—"
        gate_key = row.get("current_gate_key") or "无闸键"
        if row.get("status") == ARCHIVED_STATUS:
            basis = f"草案已归档只读：{row.get('void_reason') or '人工归档'}"
        else:
            basis = f"草案游标已当场拆分：{row.get('void_reason') or '正式签发作废联写'}"
        row["disabled_reason"] = (
            f"{basis}；当前独占正式证 {current_no}（闸键 {gate_key}），"
            f"投影只读，按钮不可再点（{BONE}）"
        )
    return rows


# ---------------------------------------------------------------------------
# 写：新建草案游标（新替换周期的入口；不触碰已封闸的正式轨）
# ---------------------------------------------------------------------------
def create_draft(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    now = _now()
    with connect() as conn:
        cid = execute(
            conn,
            """
            INSERT INTO seaworth_certificates
            (ship_id, cert_no, cert_kind, issued_at, issued_by, void_reason, superseded_by, status, remarks)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(payload["ship_id"]),
                payload["cert_no"],
                payload.get("cert_kind", "适航"),
                None,
                None,
                None,
                None,
                DRAFT_STATUS,
                payload.get("remarks", ""),
            ),
        )
        execute(
            conn,
            "INSERT INTO audit_log (actor, action, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?)",
            (actor, "draft", "seaworth_certificates", cid, payload["cert_no"], now),
        )
    with connect() as conn:
        return fetch_one(conn, "SELECT * FROM seaworth_certificates WHERE id = ?", (cid,)) or {}


# ---------------------------------------------------------------------------
# 写：草案归档（与签发争用同一草案游标；条件拆写保证至多一方成功）
# ---------------------------------------------------------------------------
def archive_draft(draft_id: int, actor: str, reason: str = "草案归档") -> dict[str, Any]:
    reason = (str(reason or "草案归档")).strip() or "草案归档"
    now = _now()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        draft = fetch_one(conn, "SELECT * FROM seaworth_certificates WHERE id = ?", (int(draft_id),))
        if not draft:
            raise CertGateError(f"草案 id={draft_id} 不存在，归档闸拒绝")
        if draft["status"] != DRAFT_STATUS:
            raise CertGateConflict(
                f"草案 {draft.get('cert_no')} 已处于「{draft['status']}」，"
                f"{BONE} 归档闸拒绝回刷：草案游标已拆分"
                f"（{draft.get('void_reason') or '已终结'}），归档投影只读"
            )
        cur = conn.execute(
            "UPDATE seaworth_certificates SET status = ?, void_reason = ? "
            "WHERE id = ? AND status = ?",
            (ARCHIVED_STATUS, f"草案归档只读：{reason}", draft_id, DRAFT_STATUS),
        )
        if cur.rowcount != 1:
            raise CertGateConflict(
                f"草案 {draft.get('cert_no')} 游标已被并发签发/归档拆分，本次归档落败，拒绝双成"
            )
        gate = fetch_one(
            conn,
            "SELECT gate_key FROM cert_gate_snapshots WHERE ship_id = ? ORDER BY id DESC LIMIT 1",
            (int(draft["ship_id"]),),
        )
        execute(
            conn,
            "INSERT INTO audit_log (actor, action, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?)",
            (
                actor,
                "archive_draft",
                "seaworth_certificates",
                int(draft_id),
                f"{draft['cert_no']} 归档：{reason}；当前闸键={gate['gate_key'] if gate else '无'}",
                now,
            ),
        )
    with connect() as conn:
        return fetch_one(conn, "SELECT * FROM seaworth_certificates WHERE id = ?", (int(draft_id),)) or {}


# ---------------------------------------------------------------------------
# 写：正式签发（04 主闸：同事务作废联写 + 闸键快照 + 拒回刷）
# ---------------------------------------------------------------------------
def issue_formal_from_draft(draft_id: int, formal_cert_no: str, actor: str) -> dict[str, Any]:
    cert_no = str(formal_cert_no or "").strip()
    if not cert_no:
        raise CertGateError("正式证号不能为空，正式签发闸拒绝")
    now = _now()
    with connect() as conn:
        # 立即取写锁：并发的签发/归档在此串行，败方随后靠状态条件被拆出。
        conn.execute("BEGIN IMMEDIATE")

        draft = fetch_one(conn, "SELECT * FROM seaworth_certificates WHERE id = ?", (int(draft_id),))
        if not draft:
            raise CertGateError(f"草案 id={draft_id} 不存在，无法走正式签发闸")
        if draft["status"] != DRAFT_STATUS:
            raise CertGateConflict(
                f"草案 {draft.get('cert_no')} 已处于「{draft['status']}」，"
                f"{BONE} 正式签发闸拒绝回刷：该草案游标已当场拆分"
                f"（{draft.get('void_reason') or '无作废联写说明'}）；请改读正式独占列表"
            )

        ship_id = int(draft["ship_id"])
        dup = fetch_one(conn, "SELECT id, status FROM seaworth_certificates WHERE cert_no = ?", (cert_no,))
        if dup:
            raise CertGateError(
                f"正式证号 {cert_no} 已存在（id={dup['id']}，状态={dup['status']}），签发闸拒绝重复入账"
            )

        # 1) 条件拆写源草案游标：rowcount != 1 说明争用落败。
        claim = conn.execute(
            "UPDATE seaworth_certificates SET status = ?, void_reason = ? "
            "WHERE id = ? AND status = ?",
            (VOID_STATUS, "已转正为正式证（drydock-04 闸）", int(draft_id), DRAFT_STATUS),
        )
        if claim.rowcount != 1:
            raise CertGateConflict(
                f"草案 {draft.get('cert_no')} 游标已被并发签发/归档拆分，本次签发落败，拒绝双成功"
            )

        # 2) 同船其余活动草案一次性作废联写（缺此联写就会草案与正式并存）。
        conn.execute(
            "UPDATE seaworth_certificates SET status = ?, void_reason = ? "
            "WHERE ship_id = ? AND status = ? AND id <> ?",
            (
                VOID_STATUS,
                "正式证签发替代（drydock-04 作废联写）",
                ship_id,
                DRAFT_STATUS,
                int(draft_id),
            ),
        )

        # 3) 正式证入账。
        formal_id = execute(
            conn,
            """
            INSERT INTO seaworth_certificates
            (ship_id, cert_no, cert_kind, issued_at, issued_by, void_reason, superseded_by, status, remarks)
            VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                ship_id,
                cert_no,
                draft.get("cert_kind") or "适航",
                now,
                actor,
                int(draft_id),
                FORMAL_STATUS,
                "由草案签发（drydock-04 闸）",
            ),
        )

        # 4) 旧权威正式证同事务被新证替代：正式集合每船独占一条，读集不互盖。
        conn.execute(
            "UPDATE seaworth_certificates SET status = ?, void_reason = ?, superseded_by = ? "
            "WHERE ship_id = ? AND status = ? AND id <> ?",
            (
                VOID_STATUS,
                f"被新正式证 {cert_no} 替代（drydock-04 闸）",
                formal_id,
                ship_id,
                FORMAL_STATUS,
                formal_id,
            ),
        )

        # 5) 闸键进坞检快照表（append-only），并落正式集合指纹。
        formal_rows = fetch_all(
            conn,
            "SELECT * FROM seaworth_certificates WHERE ship_id = ? AND status = ?",
            (ship_id, FORMAL_STATUS),
        )
        fingerprint = _fingerprint(formal_rows)
        gate_key = _gate_key(ship_id, formal_id)
        snapshot = {
            "bone": BONE,
            "form": FORMAL_PORT,
            "gate_key": gate_key,
            "ship_id": ship_id,
            "formal_cert_id": formal_id,
            "formal_cert_no": cert_no,
            "source_draft_id": int(draft_id),
            "fingerprint": fingerprint,
            "sealed_at": now,
            "actor": actor,
        }
        gate_id = execute(
            conn,
            """
            INSERT INTO cert_gate_snapshots
            (gate_key, ship_id, formal_cert_id, formal_cert_no, source_draft_id,
             track, fingerprint, snapshot_json, actor, rev, sealed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                gate_key,
                ship_id,
                formal_id,
                cert_no,
                int(draft_id),
                FORMAL_PORT,
                fingerprint,
                json.dumps(snapshot, ensure_ascii=False),
                actor,
                now,
            ),
        )

        # 6) 船态与审计（签发/闸封各留一条）。
        execute(conn, "UPDATE ships SET dock_status = '适航待证' WHERE id = ?", (ship_id,))
        execute(
            conn,
            "INSERT INTO audit_log (actor, action, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?)",
            (actor, "issue_formal", "seaworth_certificates", formal_id, f"{cert_no} gate={gate_key}", now),
        )
        execute(
            conn,
            "INSERT INTO audit_log (actor, action, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?)",
            (actor, "gate_seal", "cert_gate_snapshots", gate_id, f"{gate_key} fp={fingerprint}", now),
        )

    with connect() as conn:
        row = fetch_one(conn, "SELECT * FROM seaworth_certificates WHERE id = ?", (formal_id,)) or {}
    row["gate_key"] = gate_key
    row["fingerprint"] = fingerprint
    row["bone"] = BONE
    row["track"] = FORMAL_PORT
    return row


# ---------------------------------------------------------------------------
# 启动回填：为种子/历史库中已有的最新正式证补闸键快照（幂等）
# ---------------------------------------------------------------------------
def backfill_gate_snapshots(actor: str = "system-backfill") -> int:
    """对「每船最新一张正式证且尚无闸快照」的行补登闸键，返回补登条数。"""
    created = 0
    now = _now()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = fetch_all(
            conn,
            """
            SELECT c.* FROM seaworth_certificates c
            WHERE c.status = '正式'
              AND c.id = (
                  SELECT MAX(c2.id) FROM seaworth_certificates c2
                  WHERE c2.ship_id = c.ship_id AND c2.status = '正式'
              )
              AND NOT EXISTS (
                  SELECT 1 FROM cert_gate_snapshots g WHERE g.formal_cert_id = c.id
              )
            ORDER BY c.ship_id, c.id
            """,
        )
        for cert in rows:
            ship_id = int(cert["ship_id"])
            formal_id = int(cert["id"])
            formal_rows = fetch_all(
                conn,
                "SELECT * FROM seaworth_certificates WHERE ship_id = ? AND status = ?",
                (ship_id, FORMAL_STATUS),
            )
            fingerprint = _fingerprint(formal_rows)
            gate_key = _gate_key(ship_id, formal_id)
            snapshot = {
                "bone": BONE,
                "form": FORMAL_PORT,
                "gate_key": gate_key,
                "ship_id": ship_id,
                "formal_cert_id": formal_id,
                "formal_cert_no": cert["cert_no"],
                "source_draft_id": cert.get("superseded_by"),
                "fingerprint": fingerprint,
                "sealed_at": now,
                "actor": actor,
                "backfill": True,
            }
            execute(
                conn,
                """
                INSERT INTO cert_gate_snapshots
                (gate_key, ship_id, formal_cert_id, formal_cert_no, source_draft_id,
                 track, fingerprint, snapshot_json, actor, rev, sealed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    gate_key,
                    ship_id,
                    formal_id,
                    cert["cert_no"],
                    cert.get("superseded_by"),
                    FORMAL_PORT,
                    fingerprint,
                    json.dumps(snapshot, ensure_ascii=False),
                    actor,
                    now,
                ),
            )
            created += 1
    return created

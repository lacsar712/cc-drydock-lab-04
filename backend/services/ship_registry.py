"""船名册 service — drydock-04：船名册适航列改读正式证独占集合."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from db import connect, execute, fetch_all, fetch_one

# 04 切口：船名册列表通过闸键快照的当前行 LEFT JOIN 出「独占正式证号/闸键」，
# 不从 seaworth_certificates 合并口自取（草案影不得在船名册冒充齐套）。
_SHIP_CERT_JOIN = """
LEFT JOIN (
    SELECT g1.ship_id, g1.gate_key, g1.formal_cert_no, g1.formal_cert_id
    FROM cert_gate_snapshots g1
    WHERE g1.id = (
        SELECT MAX(g2.id) FROM cert_gate_snapshots g2 WHERE g2.ship_id = g1.ship_id
    )
) g ON g.ship_id = s.id
LEFT JOIN seaworth_certificates gc ON gc.id = g.formal_cert_id
"""


def list_ships(status: str | None = None) -> list[dict[str, Any]]:
    sql = f"""
    SELECT s.*,
           g.formal_cert_no AS formal_cert_no,
           g.gate_key AS cert_gate_key,
           gc.status AS formal_cert_status
    FROM ships s
    {_SHIP_CERT_JOIN}
    """
    with connect() as conn:
        if status:
            return fetch_all(
                conn,
                sql + " WHERE s.dock_status = ? ORDER BY s.ship_name",
                (status,),
            )
        return fetch_all(conn, sql + " ORDER BY s.ship_name")


def get_ship(ship_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        return fetch_one(conn, "SELECT * FROM ships WHERE id = ?", (ship_id,))


def ship_cert_readiness(ship_id: int) -> dict[str, Any]:
    """船名册单船适航对照：只读正式闸轨；草案影只进可读拒因说明。"""
    ship = get_ship(ship_id)
    base: dict[str, Any] = {"ship_id": int(ship_id)}
    if not ship:
        return {
            **base,
            "exists": False,
            "port": "formal-exclusive",
            "formal_ready": False,
            "formal_cert_no": None,
            "gate_key": None,
            "reason": "船舶不存在，适航对照无对象",
        }
    with connect() as conn:
        gate = fetch_one(
            conn,
            """
            SELECT g.gate_key, g.formal_cert_no, g.formal_cert_id, c.status AS cert_status
            FROM cert_gate_snapshots g
            JOIN seaworth_certificates c ON c.id = g.formal_cert_id
            WHERE g.ship_id = ?
            ORDER BY g.id DESC LIMIT 1
            """,
            (int(ship_id),),
        )
        draft_rows = fetch_all(
            conn,
            "SELECT cert_no FROM seaworth_certificates WHERE ship_id = ? AND status = '草案' ORDER BY id",
            (int(ship_id),),
        )
    if gate and gate.get("cert_status") == "正式":
        return {
            **base,
            "exists": True,
            "port": "formal-exclusive",
            "formal_ready": True,
            "formal_cert_no": gate["formal_cert_no"],
            "gate_key": gate["gate_key"],
            "formal_cert_id": gate["formal_cert_id"],
            "reason": f"独占正式证 {gate['formal_cert_no']} 已落闸（{gate['gate_key']}）",
        }
    if draft_rows:
        nos = "、".join(d["cert_no"] for d in draft_rows)
        reason = (
            f"仅有草案游标 {nos}，未走 drydock-04 正式签发闸；"
            "船名册不得把草案影标成正式齐套"
        )
    else:
        reason = "正式证独占集合为空（无闸键快照），适航未齐套"
    return {
        **base,
        "exists": True,
        "port": "formal-exclusive",
        "formal_ready": False,
        "formal_cert_no": None,
        "gate_key": None,
        "reason": reason,
    }


def create_ship(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    with connect() as conn:
        sid = execute(
            conn,
            """
            INSERT INTO ships (imo_code, ship_name, ship_type, gross_tonnage, flag_state,
                               dock_status, last_drydock_at, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload["imo_code"],
                payload["ship_name"],
                payload["ship_type"],
                float(payload["gross_tonnage"]),
                payload["flag_state"],
                payload.get("dock_status", "在港待坞"),
                payload.get("last_drydock_at"),
                payload.get("notes", ""),
                now,
            ),
        )
        execute(
            conn,
            "INSERT INTO audit_log (actor, action, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?)",
            (actor, "create", "ships", sid, payload["ship_name"], now),
        )
    row = get_ship(sid)
    return row or {}


def update_ship_status(ship_id: int, dock_status: str, actor: str) -> dict[str, Any] | None:
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    with connect() as conn:
        execute(
            conn,
            "UPDATE ships SET dock_status = ? WHERE id = ?",
            (dock_status, ship_id),
        )
        execute(
            conn,
            "INSERT INTO audit_log (actor, action, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?)",
            (actor, "status", "ships", ship_id, dock_status, now),
        )
    return get_ship(ship_id)


def ship_summary() -> list[dict[str, Any]]:
    with connect() as conn:
        return fetch_all(
            conn,
            """
            SELECT dock_status AS label, COUNT(*) AS cnt
            FROM ships GROUP BY dock_status ORDER BY cnt DESC
            """,
        )

"""影子对账 -04：同事务联查「正式闸轨」与「草案影轨」.

骨签：drydock-04-正式签发作废草案闸
用途：
- 正式轨权威 = cert_gate_snapshots 最新快照指向的 seaworth_certificates 正式证；
- 草案影轨 = 其余所有证书行（草案/作废/已归档，以及被替代的旧正式证），
  只计算指纹与留痕，``counts_as_formal`` 恒为 False；
- 任何「只有草案影却报 formal_ready=True」的口径都在此被钉为假绿风险
  （flags=DRAFT_SHADOW_ONLY / MULTIPLE_FORMAL_ROWS / GATE_FINGERPRINT_MISMATCH）。

本模块是 Side A（正式证分轨独占）的只读联查口；Side B 的旁路账册双写
在封板时已被否决，故这里不写任何旁路账，只做同事务联查对账。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from db import connect, fetch_all, fetch_one  # noqa: F401  (fetch_one 保留给脚本/扩展)
from services.seaworth_cert import BONE, FORMAL_PORT, GATE_KEY_PREFIX


def _shadow_fingerprint(rows: list[dict[str, Any]]) -> str:
    canon = json.dumps(
        [
            {
                "id": r.get("id"),
                "cert_no": r.get("cert_no"),
                "status": r.get("status"),
                "void_reason": r.get("void_reason"),
            }
            for r in sorted(rows, key=lambda r: int(r.get("id") or 0))
        ],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


def _formal_fingerprint(rows: list[dict[str, Any]]) -> str:
    canon = json.dumps(
        [
            {
                "id": r.get("id"),
                "cert_no": r.get("cert_no"),
                "status": r.get("status"),
                "issued_at": r.get("issued_at"),
                "issued_by": r.get("issued_by"),
            }
            for r in sorted(rows, key=lambda r: int(r.get("id") or 0))
        ],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


def shadow_reconcile(ship_id: int | None = None) -> dict[str, Any]:
    """在一个只读事务内联查两轨，返回逐船对账报告。"""
    generated_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    ship_params: tuple = (int(ship_id),) if ship_id is not None else ()

    with connect() as conn:
        # 同事务一致性快照：所有联查都在同一个 BEGIN 内完成。
        conn.execute("BEGIN")

        ships = fetch_all(
            conn,
            "SELECT id, ship_name, imo_code FROM ships"
            + (" WHERE id = ?" if ship_id is not None else "")
            + " ORDER BY id",
            ship_params,
        )
        certs = fetch_all(
            conn,
            "SELECT * FROM seaworth_certificates"
            + (" WHERE ship_id = ?" if ship_id is not None else "")
            + " ORDER BY ship_id, id",
            ship_params,
        )
        gates = fetch_all(
            conn,
            """
            SELECT g.* FROM cert_gate_snapshots g
            JOIN (
                SELECT ship_id, MAX(id) AS max_id FROM cert_gate_snapshots
                GROUP BY ship_id
            ) latest ON latest.max_id = g.id
            """
            + (" WHERE g.ship_id = ?" if ship_id is not None else ""),
            ship_params,
        )

    gate_by_ship: dict[int, dict[str, Any]] = {int(g["ship_id"]): g for g in gates}
    certs_by_ship: dict[int, list[dict[str, Any]]] = {}
    for c in certs:
        certs_by_ship.setdefault(int(c["ship_id"]), []).append(c)

    report_ships: list[dict[str, Any]] = []
    misclassified = 0
    formal_ready_n = 0
    draft_only_n = 0

    for ship in ships:
        sid = int(ship["id"])
        sc = certs_by_ship.get(sid, [])
        gate = gate_by_ship.get(sid)
        gate_cert_id = int(gate["formal_cert_id"]) if gate else None
        gate_cert = next((c for c in sc if int(c["id"]) == gate_cert_id), None)

        formal_rows = [c for c in sc if c.get("status") == "正式"]
        fp_now = _formal_fingerprint(formal_rows)
        fingerprint_match = bool(gate and gate.get("fingerprint") and gate["fingerprint"] == fp_now)
        formal_ready = bool(
            gate
            and gate_cert is not None
            and gate_cert.get("status") == "正式"
            and fingerprint_match
        )
        if formal_ready:
            formal_ready_n += 1

        shadows: list[dict[str, Any]] = []
        rogue_formal: list[dict[str, Any]] = []
        for c in sc:
            if gate_cert_id is not None and int(c["id"]) == gate_cert_id:
                continue  # 闸键权威正式证属于正式轨，不进影册
            if c.get("status") == "正式":
                # 存在未被当前闸键指向的「正式」行 = 双正式/读集互盖风险。
                rogue_formal.append(c)
                misclassified += 1
            shadows.append(
                {
                    "id": c["id"],
                    "cert_no": c.get("cert_no"),
                    "status": c.get("status"),
                    "cert_kind": c.get("cert_kind"),
                    "void_reason": c.get("void_reason"),
                    "superseded_by": c.get("superseded_by"),
                    "track": "draft-shadow",
                    "counts_as_formal": False,
                    "actionable": c.get("status") == "草案",
                }
            )

        shadow_fp = _shadow_fingerprint(shadows)
        has_any_cert = bool(sc)
        draft_only = has_any_cert and not formal_ready
        if draft_only:
            draft_only_n += 1

        flags: list[str] = []
        if draft_only:
            flags.append("DRAFT_SHADOW_ONLY")
        if rogue_formal:
            flags.append("MULTIPLE_FORMAL_ROWS")
        if gate and not fingerprint_match:
            flags.append("GATE_FINGERPRINT_MISMATCH")
        if gate and gate.get("gate_key", "").startswith(GATE_KEY_PREFIX) is False:
            flags.append("GATE_KEY_BONE_MISMATCH")

        report_ships.append(
            {
                "ship_id": sid,
                "ship_name": ship.get("ship_name"),
                "imo_code": ship.get("imo_code"),
                "gate_key": gate.get("gate_key") if gate else None,
                "gate_rev": int(gate["rev"]) if gate else 0,
                "formal_cert_id": gate_cert_id,
                "formal_cert_no": (gate_cert or {}).get("cert_no") if gate_cert else (gate.get("formal_cert_no") if gate else None),
                "formal_status": (gate_cert or {}).get("status") if gate_cert else None,
                "fingerprint": gate.get("fingerprint") if gate else None,
                "fingerprint_now": fp_now if formal_rows else None,
                "fingerprint_match": fingerprint_match,
                "formal_ready": formal_ready,
                "draft_only": draft_only,
                "shadow_count": len(shadows),
                "shadow_fingerprint": shadow_fp if shadows else "",
                "flags": flags,
                "shadows": shadows,
            }
        )

    return {
        "bone": BONE,
        "form": FORMAL_PORT,
        "mode": "formal-exclusive-track-a",
        "generated_at": generated_at,
        "scope_ship_id": ship_id,
        "ships": report_ships,
        "summary": {
            "ships": len(report_ships),
            "formal_ready": formal_ready_n,
            "draft_only": draft_only_n,
            "misclassified": misclassified,
        },
    }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="drydock-04 影子对账（同事务联查）")
    parser.add_argument("--ship-id", type=int, default=None)
    args = parser.parse_args()
    print(json.dumps(shadow_reconcile(args.ship_id), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

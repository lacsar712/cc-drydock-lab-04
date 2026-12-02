#!/usr/bin/env python3
"""shadow_reconcile_dd04 — 「同事务双写联查影子对账-04」产出脚本.

骨签：drydock-04-正式签发作废草案闸

在独立进程中打开巡检/压测所用的 DRYDOCK_DATA 库，调用
services.cert_reconcile.shadow_reconcile（单只读事务内 JOIN 联查
正式闸轨 cert_gate_snapshots 与草案影轨 seaworth_certificates），
把完整对账 JSON 写到 artifacts/dd04/shadow_reconcile.json。

用法：
  python3 scripts/shadow_reconcile_dd04.py \
      --data-dir /dev/shm/dd04-patrol-data \
      --out /workspace/artifacts/dd04/shadow_reconcile.json
退出码：summary.misclassified == 0 → 0，否则 1。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
DEFAULT_OUT = ROOT / "artifacts" / "dd04" / "shadow_reconcile.json"


def main() -> int:
    parser = argparse.ArgumentParser(description="同事务双写联查影子对账-04")
    parser.add_argument("--data-dir", default="/dev/shm/dd04-patrol-data",
                        help="目标 SQLite 所在数据目录（须与运行中的服务一致）")
    parser.add_argument("--ship-id", type=int, default=None)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    # 必须在 import db 之前设定，db.DB_PATH 在导入时按 DRYDOCK_DATA 求值。
    os.environ["DRYDOCK_DATA"] = args.data_dir
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))

    from services.cert_reconcile import shadow_reconcile  # noqa: E402

    report = shadow_reconcile(args.ship_id)
    report["artifact"] = "同事务双写联查影子对账-04"
    report["generated_by"] = "scripts/shadow_reconcile_dd04.py"
    report["script_run_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    report["data_dir"] = args.data_dir

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("SHADOW_RECONCILE_DD04")
    print(json.dumps({
        "bone": report["bone"],
        "form": report["form"],
        "mode": report["mode"],
        "data_dir": args.data_dir,
        "summary": report["summary"],
        "ship_scope": [
            {
                "ship_id": s["ship_id"],
                "ship_name": s["ship_name"],
                "gate_key": s["gate_key"],
                "formal_cert_no": s["formal_cert_no"],
                "formal_ready": s["formal_ready"],
                "draft_only": s["draft_only"],
                "shadow_count": s["shadow_count"],
                "flags": s["flags"],
            }
            for s in report["ships"]
        ],
    }, ensure_ascii=False, indent=2))
    print(f"SHADOW_RECONCILE_DD04 wrote {out_path}")
    if report["summary"]["misclassified"] != 0:
        print("SHADOW_RECONCILE_DD04 FAIL: misclassified != 0", file=sys.stderr)
        return 1
    print("SHADOW_RECONCILE_DD04 PASS: 草案影从未被误标正式齐套")
    return 0


if __name__ == "__main__":
    sys.exit(main())

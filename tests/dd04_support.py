"""drydock-04 测试共享夹具支撑（骨签：drydock-04-正式签发作废草案闸）.

职责：
- 为每个用例构造隔离的 DRYDOCK_DATA 目录与 SQLite 库；
- 初始化 schema 并载入种子（含「恒岳粮运」正式证 + 替代草案夹具）；
- 提供 Starlette TestClient 与 dispatcher/observer 登录态；
- 动态把 db.DB_PATH 指向当前实验室，保证 service 层线程争用与 HTTP 同库。

注意：本模块只依赖基线已有的 db/seed，04 新增能力由各测试文件在
用例内部 import，使「先红」阶段能精确暴露缺失的闸口契约。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


class Lab:
    """一个隔离的坞检实验室（独立数据目录 + 已登录 TestClient）。"""

    def __init__(self, prefix: str = "dd04-lab-") -> None:
        # 本容器 overlay/9p 上 SQLite 提交 fsync 秒级；优先 tmpfs，保证争用测试节奏。
        base = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
        self.data_dir = Path(tempfile.mkdtemp(prefix=prefix, dir=base))
        os.environ["DRYDOCK_DATA"] = str(self.data_dir)

        import db  # noqa: E402

        self.db = db
        db.DATA_DIR = self.data_dir
        db.DB_PATH = self.data_dir / "drydock.sqlite3"
        db.init_schema()

        import seed  # noqa: E402

        seed.seed_data()
        self.seed = seed

        from starlette.testclient import TestClient  # noqa: E402
        import main  # noqa: E402
        from services.seaworth_cert import backfill_gate_snapshots  # noqa: E402

        self.main = main
        self.app = main.app
        # 镜像生产 main 启动流程：为种子里已有的正式证补登闸键快照（幂等）。
        backfill_gate_snapshots()
        self.client = TestClient(self.app)

    # ---- 登录 / 请求 -------------------------------------------------
    def login(self, username: str = "dispatcher", password: str = "drydock") -> Any:
        resp = self.client.post(
            "/login",
            data={"username": username, "password": password},
            follow_redirects=False,
        )
        assert resp.status_code in (303, 200), f"登录失败 {resp.status_code}: {resp.text}"
        return resp

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.client.get(path, **kwargs)

    def post(self, path: str, body: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        if body is not None:
            kwargs["json"] = body
        return self.client.post(path, **kwargs)

    # ---- 业务定位 ----------------------------------------------------
    def ship_by_name(self, name: str) -> dict[str, Any] | None:
        resp = self.get("/api/ships")
        assert resp.status_code == 200, resp.text
        for ship in resp.json().get("items", []):
            if ship.get("ship_name") == name:
                return ship
        return None

    def certs(self, path: str, ship_id: int | None = None) -> list[dict[str, Any]]:
        url = path if ship_id is None else f"{path}?ship_id={ship_id}"
        resp = self.get(url)
        assert resp.status_code == 200, f"{url} -> {resp.status_code} {resp.text}"
        return resp.json().get("items", [])

    def service(self, module_name: str) -> Any:
        import importlib

        return importlib.import_module(module_name)

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass

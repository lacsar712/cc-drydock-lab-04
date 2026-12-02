"""坞检台 Starlette application entry."""
from __future__ import annotations

from starlette.applications import Starlette

from starlette.middleware.sessions import SessionMiddleware

from auth import session_middleware_kwargs
from routes.api import api_routes
from routes.pages import page_routes
from routes.stubs import stub_routes
from seed import seed_data
from services.seaworth_cert import backfill_gate_snapshots

seed_data()
# drydock-04：为种子/历史库中已有正式证补登闸键快照（幂等），
# 保证「正式证独占列表」在首次签发前就有权威挂键。
backfill_gate_snapshots()

app = Starlette(
    debug=False,
    routes=[*page_routes, *api_routes, *stub_routes],
)
app.add_middleware(SessionMiddleware, **session_middleware_kwargs())
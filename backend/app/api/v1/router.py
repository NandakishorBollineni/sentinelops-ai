from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.routes import (
    alerts,
    approvals,
    audit,
    auth,
    health,
    incidents,
    knowledge,
    organizations,
    scenarios,
    services,
    webhooks,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(organizations.router)
api_router.include_router(services.router)
api_router.include_router(incidents.router)
api_router.include_router(audit.router)
api_router.include_router(webhooks.router)
api_router.include_router(alerts.router)
api_router.include_router(scenarios.router)
api_router.include_router(approvals.router)
api_router.include_router(knowledge.router)

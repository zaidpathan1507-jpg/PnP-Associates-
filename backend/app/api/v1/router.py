from fastapi import APIRouter, Depends

from app.api.v1.rate_limit import enforce_api_limit
from app.api.v1.routes import (
    admin_accounts, assessor_workspace, assessors, auth, business, dashboard, health, invoices, ocr,
    password_reset, payments, projects, records, reports, workspace,
)

api_router = APIRouter()
api_router.include_router(health.router)

limited_router = APIRouter(dependencies=[Depends(enforce_api_limit)])
for module in (
    auth, password_reset, assessors, assessor_workspace, admin_accounts, ocr, payments,
    records, projects, invoices, reports, business, dashboard, workspace,
):
    limited_router.include_router(module.router)

api_router.include_router(limited_router)

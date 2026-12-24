"""Entitlement access, local spending guidance and Stripe Connect onboarding."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.authz.roles import role_allows
from app.authz.workspace import (
    assert_venture_access,
    assert_workspace_access,
    subject_person_id,
)
from app.billing.entitlements import current_plan
from app.billing.lease import is_ephemeral, public_key_b64, sign_lease
from app.core.local_mode import is_local
from app.payments.errors import ProviderUnavailable
from app.payments.flags import payments_accepting, payments_closed_detail
from app.workspaces.service import role_of

router = APIRouter(tags=["billing"])
local_router = APIRouter(tags=["billing"])


def local_payment_guidance():
    raise HTTPException(404, "To manage your spending, open Settings > Keys and connections > Your monthly spend cap.")


for path, methods in (
    ("/billing/checkout", ["POST"]),
    ("/billing/callback", ["GET"]),
    ("/ventures/{venture_id}/billing/stripe/connect", ["GET", "POST"]),
    ("/workspaces/{workspace_id}/billing/stripe/connect", ["GET", "POST"]),
    ("/ventures/{venture_id}/credits/packs", ["GET"]),
    ("/ventures/{venture_id}/credits/orders", ["GET"]),
    ("/ventures/{venture_id}/credits/request", ["POST"]),
    ("/ventures/{venture_id}/credits/topup", ["POST"]),
    ("/payments/stub/checkout/{provider_order_id}", ["GET"]),
):
    local_router.add_api_route(path, local_payment_guidance, methods=methods, include_in_schema=False)


class ConnectStartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country: str = Field(default="US", pattern="^[A-Z]{2}$")
    return_path: str | None = None


@router.get("/entitlement")
@local_router.get("/entitlement")
def get_entitlement(
    workspace_id: str | None = None,
    x_subject: str | None = Header(default=None, alias="X-Subject"),
):
    person_id = subject_person_id(x_subject)
    if workspace_id:
        assert_workspace_access(workspace_id, x_subject)
    plan = current_plan(workspace_id=workspace_id, person_id=person_id)
    if is_local():
        return {"mode": "local", "status": "active", "features": list(plan.features), "payments_accepting": False}
    lease = sign_lease(plan, subject=x_subject or person_id or "unknown")
    return {
        "plan": plan.tier,
        "status": plan.status,
        "features": list(plan.features),
        "seats_used": plan.seats_used,
        "seats_max": plan.seats,
        "trial_ends_at": plan.trial_ends_at,
        "current_period_end": plan.current_period_end,
        "lease": lease,
        "public_key": public_key_b64(),
        "ephemeral": is_ephemeral(),
        "payments_accepting": payments_accepting(),
    }


@local_router.get("/billing/plans", include_in_schema=False)
def list_plans():
    return {"mode": "local", "accepting": False, "items": []}


@router.get("/ventures/{venture_id}/billing/stripe/connect")
def get_stripe_connect(
    venture_id: str,
    x_subject: str | None = Header(default=None, alias="X-Subject"),
):
    _vid, workspace_id = assert_venture_access(venture_id, x_subject)
    from app.payments.connect import refresh_account, status_for_workspace

    try:
        return refresh_account(workspace_id)
    except ProviderUnavailable:
        return status_for_workspace(workspace_id)


@router.post("/ventures/{venture_id}/billing/stripe/connect")
def start_stripe_connect(
    venture_id: str,
    body: ConnectStartBody | None = None,
    x_subject: str | None = Header(default=None, alias="X-Subject"),
):
    _vid, workspace_id = assert_venture_access(venture_id, x_subject)
    if not role_allows(role_of(workspace_id, subject_person_id(x_subject)), "manage_billing"):
        raise HTTPException(status_code=403, detail={"code": "workspace_admin_required"})
    if not payments_accepting():
        raise HTTPException(status_code=403, detail=payments_closed_detail())
    payload = body or ConnectStartBody()
    path = payload.return_path or f"/v/{venture_id}/connect/stripe"
    from app.payments.connect import start_onboarding

    try:
        return start_onboarding(
            workspace_id=workspace_id,
            return_path=path,
            country=payload.country,
        )
    except ProviderUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"error": {"code": exc.code, "message": "Stripe Connect is not configured."}},
        ) from exc


@router.get("/workspaces/{workspace_id}/billing/stripe/connect")
def get_workspace_stripe_connect(
    workspace_id: str,
    x_subject: str | None = Header(default=None, alias="X-Subject"),
):
    assert_workspace_access(workspace_id, x_subject)
    from app.payments.connect import refresh_account, status_for_workspace

    try:
        return refresh_account(workspace_id)
    except ProviderUnavailable:
        return status_for_workspace(workspace_id)


@router.post("/workspaces/{workspace_id}/billing/stripe/connect")
def start_workspace_stripe_connect(
    workspace_id: str,
    body: ConnectStartBody | None = None,
    x_subject: str | None = Header(default=None, alias="X-Subject"),
):
    assert_workspace_access(workspace_id, x_subject)
    if not role_allows(role_of(workspace_id, subject_person_id(x_subject)), "manage_billing"):
        raise HTTPException(status_code=403, detail={"code": "workspace_admin_required"})
    if not payments_accepting():
        raise HTTPException(status_code=403, detail=payments_closed_detail())
    payload = body or ConnectStartBody()
    path = payload.return_path or "/account"
    from app.payments.connect import start_onboarding

    try:
        return start_onboarding(
            workspace_id=workspace_id,
            return_path=path,
            country=payload.country,
        )
    except ProviderUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"error": {"code": exc.code, "message": "Stripe Connect is not configured."}},
        ) from exc

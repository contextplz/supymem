"""Local access is independent of legacy subscription records."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tests.company_os_harness import load_company_os_app


@pytest.fixture()
def billing_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPYMEM_MODE", "hosted")
    monkeypatch.setenv("COMPANY_OS_DB_URL", f"sqlite:///{tmp_path}/billing.db")
    monkeypatch.setenv("COMPANY_OS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PAYMENTS_ACCEPTING", "1")
    load_company_os_app()
    from app import state

    state.reset_db_factory()
    now = datetime(2026, 1, 31, 12, tzinfo=timezone.utc)
    monkeypatch.setattr("app.billing.entitlements.utcnow", lambda: now)
    return now


@pytest.mark.parametrize("workspace", ["warehouse", "family_walks"])
def test_local_access_does_not_create_or_require_a_hosted_subscription(tmp_path, monkeypatch, workspace):
    from sqlalchemy import select

    monkeypatch.setenv("SUPYMEM_MODE", "local")
    monkeypatch.setenv("COMPANY_OS_DB_URL", f"sqlite:///{tmp_path}/billing.db")
    load_company_os_app()
    from app.billing.entitlements import current_plan
    from app.db.models import PlanSubscription
    from app.state import db

    plan = current_plan(workspace_id=workspace, person_id=None)
    assert (plan.tier, plan.status, plan.seats) == ("local", "active", None)
    assert plan.allows("harness_research")
    with db()() as session:
        assert session.scalar(select(PlanSubscription.id)) is None


@pytest.mark.parametrize("tier", ["pro", "team"])
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_paid_period_expiry(billing_env, tier, offset):
    from app.billing.entitlements import _RENEWAL_GRACE, current_plan
    from app.billing.plans import TIERS
    from app.db.models import PlanSubscription
    from app.state import db

    with db()() as session:
        session.add(PlanSubscription(
            id="pln_legacy", workspace_id="wsp_paid", tier=tier, status="active",
            seats=TIERS[tier]["seats"], created_at=billing_env, updated_at=billing_env,
            current_period_end=billing_env - _RENEWAL_GRACE + timedelta(seconds=offset),
        ))
        session.commit()
    for _ in range(2):
        plan = current_plan(workspace_id="wsp_paid", person_id=None)
        assert plan.status == ("expired" if offset <= 0 else "active")
        assert plan.tier == ("free" if offset <= 0 else tier)
        assert plan.seats == TIERS[plan.tier]["seats"]
        assert plan.allows("cloud_agents") is (offset > 0)


def test_trial_expiry_still_downgrades(billing_env, monkeypatch):
    from app.billing.entitlements import current_plan

    trial = current_plan(workspace_id="wsp_trial", person_id=None)
    assert trial.status == "trialing"
    monkeypatch.setattr("app.billing.entitlements.utcnow", lambda: billing_env + timedelta(days=14))
    expired = current_plan(workspace_id="wsp_trial", person_id=None)
    assert (expired.status, expired.tier, expired.seats) == ("expired", "free", 1)

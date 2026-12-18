"""The public backend does not sell Supymem plans, even with legacy settings."""

from tests.company_os_harness import load_company_os_app


def test_stripe_connect_is_separate_from_supymem_checkout(monkeypatch):
    monkeypatch.setenv("PAYMENTS_ACCEPTING", "1")
    load_company_os_app()
    from app.api.billing_api import router

    paths = {route.path for route in router.routes}
    assert {"/entitlement", "/ventures/{venture_id}/billing/stripe/connect",
            "/workspaces/{workspace_id}/billing/stripe/connect"} <= paths
    assert paths.isdisjoint({"/billing/plans", "/billing/checkout", "/billing/callback"})

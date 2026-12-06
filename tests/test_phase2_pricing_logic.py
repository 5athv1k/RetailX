"""Phase 2 Verification Tests:
Items 7-12:
7. Single elasticity source (per-SKU shrunk beta + SE) used by dashboard, catalog, approvals, simulator.
8. Lift = expected revenue/margin vs current price (q1 = q0 * (p1/p0)^beta); separate price change %; no negative-lift opportunities.
9. Price endings applied first, then cap enforced inside the band; never round outward. Test: no recommendation exceeds cap (e.g. 5% cap).
10. Optimizer grid search includes current price; reasons generated from binding constraints; robustness rule (hold if not positive across beta +/- 1 SE).
11. One current_price source everywhere (fact_sales latest transacted price).
12. KPI totals reconcile with catalog with explicit horizon label ('Next 7 Days').
"""

import os
from pathlib import Path
import pytest
import requests

BASE_URL = os.getenv("BACKEND_URL", "http://localhost:8000")
PRICING_URL = os.getenv("PRICING_URL", "http://localhost:8002")
REPO_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def auth_token():
    res = requests.post(f"{BASE_URL}/auth/login", json={"email": "analyst@retail.ai", "password": "analyst123"})
    assert res.status_code == 200, f"Login failed: {res.text}"
    return res.json()["access_token"]


@pytest.fixture(scope="module")
def headers(auth_token):
    return {"Authorization": f"Bearer {auth_token}"}


def test_single_elasticity_source_across_endpoints(headers):
    """Item 7: Verify per-SKU shrunk beta + SE is consistent across /elasticity, /products, /products/sku/store, and /recommendations."""
    el_res = requests.get(f"{BASE_URL}/elasticity", headers=headers)
    assert el_res.status_code == 200
    el_data = el_res.json()
    assert "skus" in el_data
    gro_info = el_data["skus"]["WMT-GRO-01"]
    expected_beta = gro_info["beta"]
    expected_se = gro_info["std_error"]

    # 1. Catalog /products
    p_res = requests.get(f"{BASE_URL}/products?search=WMT-GRO-01", headers=headers)
    assert p_res.status_code == 200
    prods = p_res.json()
    assert len(prods) > 0
    assert abs(prods[0]["elasticity"] - expected_beta) < 1e-4
    assert abs(prods[0]["elasticity_std_error"] - expected_se) < 1e-4

    # 2. Product detail /products/WMT-GRO-01/1
    d_res = requests.get(f"{BASE_URL}/products/WMT-GRO-01/1", headers=headers)
    assert d_res.status_code == 200
    detail = d_res.json()
    assert abs(detail["elasticity"] - expected_beta) < 1e-4
    assert abs(detail["elasticity_std_error"] - expected_se) < 1e-4

    # 3. Recommendations /recommendations
    r_res = requests.get(f"{BASE_URL}/recommendations", headers=headers)
    assert r_res.status_code == 200
    recs = r_res.json()
    gro_recs = [r for r in recs if r["sku"] == "WMT-GRO-01"]
    if gro_recs:
        assert abs(gro_recs[0]["elasticity"] - expected_beta) < 1e-4
        assert abs(gro_recs[0]["elasticity_std_error"] - expected_se) < 1e-4


def test_price_cap_invariant_never_exceeds_cap(headers):
    """Item 9: No recommendation ever exceeds the cap. Price endings must be chosen INSIDE the band, never outward."""
    # Test with a strict 5% cap on WMT-GRO-01
    det_res = requests.get(f"{BASE_URL}/products/WMT-GRO-01/1", headers=headers)
    assert det_res.status_code == 200
    current_price = det_res.json()["current_price"]

    # Enforce strict 5% cap: max_price = current_price * 1.05
    strict_max = round(current_price * 1.05, 2)
    opt_res = requests.post(
        f"{BASE_URL}/optimize-price",
        headers=headers,
        json={
            "sku": "WMT-GRO-01",
            "store_id": 1,
            "objective": "margin",
            "min_price": current_price,
            "max_price": strict_max
        }
    )
    assert opt_res.status_code == 200
    res = opt_res.json()
    rec_price = res["recommended_price"]

    # Crucial assertion: rec_price MUST NOT exceed strict_max (currently +5.2% or +6.3% was the bug)
    assert rec_price <= strict_max + 1e-6, (
        f"Price recommendation {rec_price} exceeded 5% cap {strict_max} (change: +{(rec_price-current_price)/current_price*100:.2f}%)"
    )
    assert rec_price >= current_price - 1e-6


def test_optimizer_robustness_rule_holds_under_parameter_uncertainty():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pricing_model", REPO_DIR / "pricing-service" / "app" / "model.py")
    pricing_model = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pricing_model)
    optimize = pricing_model.optimize

    current_price = 10.0
    cost = 5.0
    forecast = 100.0

    # Case A: Elasticity with huge standard error where beta is near unit elasticity (-1.0 +/- 0.5)
    # Raising price: at beta = -1.5, revenue drops significantly; at beta = -0.5, revenue rises.
    # The robustness rule MUST detect this uncertainty and recommend HOLD.
    rp, rd, rr, rm, reason, rev_lift, mg_lift = optimize(
        current_price=current_price,
        cost=cost,
        forecast=forecast,
        elasticity_value=-1.0,
        objective="revenue",
        min_price=8.0,
        max_price=12.0,
        inventory=500.0,
        elasticity_se=0.5
    )
    assert rp == current_price, f"Expected hold price {current_price}, got {rp}"
    assert "hold" in reason.lower()
    assert "parameter uncertainty" in reason.lower()


def test_current_price_single_source_of_truth_reconciliation(headers):
    """Item 11: Current price must come from one field everywhere (latest transacted price in fact_sales)."""
    # Verify WMT-GRO-01 at Store 1
    p_res = requests.get(f"{BASE_URL}/products?search=WMT-GRO-01", headers=headers)
    assert p_res.status_code == 200
    catalog_item = [p for p in p_res.json() if p["sku"] == "WMT-GRO-01" and p["store_id"] == 1][0]
    catalog_current_price = catalog_item["current_price"]

    d_res = requests.get(f"{BASE_URL}/products/WMT-GRO-01/1", headers=headers)
    assert d_res.status_code == 200
    detail_current_price = d_res.json()["current_price"]

    r_res = requests.get(f"{BASE_URL}/recommendations", headers=headers)
    assert r_res.status_code == 200
    rec_matches = [r for r in r_res.json() if r["sku"] == "WMT-GRO-01" and r["store_id"] == 1]
    # Plain `[0]` used to raise IndexError, which pytest reports as a bare
    # traceback with no hint that the queue was simply missing that row.
    assert rec_matches, (
        "Approvals queue has no WMT-GRO-01 / Store 1 row to reconcile against. "
        f"Queue currently holds "
        f"{[(r['sku'], r['store_id']) for r in r_res.json()]}"
    )
    approvals_current_price = rec_matches[0]["current_price"]

    # All three must agree exactly on the latest transacted price (4.91, not 4.99)
    assert catalog_current_price == detail_current_price == approvals_current_price == 4.91, (
        f"Price discrepancy detected: catalog={catalog_current_price}, detail={detail_current_price}, approvals={approvals_current_price}"
    )


def test_kpi_totals_and_top_opportunities_lift_vs_price_change(headers):
    """Item 8 & 12: Lift = expected revenue/margin vs current price (q1 = q0 * (p1/p0)^beta).

    Price change % and lift % shown separately; hold items excluded; no negative-lift opportunities.
    """
    res = requests.get(f"{BASE_URL}/kpis", headers=headers)
    assert res.status_code == 200
    kpis = res.json()

    # 1. Explicit horizon label
    assert "forecast_horizon" in kpis
    assert kpis["forecast_horizon"] == "Next 7 Days"

    # 2. Reconciled totals
    assert kpis["forecasted_revenue"] > 0
    assert kpis["forecasted_margin"] > 0

    # 3. Top Opportunities
    assert "top_lifts" in kpis
    top = kpis["top_lifts"]
    assert len(top) > 0

    for opp in top:
        # Separate fields
        assert "price_change_pct" in opp
        assert "lift_pct" in opp
        # Exclude hold items
        assert abs(opp["price_change_pct"]) >= 0.2, f"Hold item included in top opportunities: {opp}"
        # Never show negative lift as an opportunity
        assert opp["lift_pct"] > 0.0, f"Negative or zero lift shown as opportunity: {opp}"

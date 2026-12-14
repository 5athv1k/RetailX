"""Phase 4 Security, Studio, and Specification Tests:
Items 19-22:
19. Real JWT auth with roles; 403 on backend when analyst tries to approve/reject/override.
20. Upload Studio enhancements and warnings (cost defaulted to 60%, date format ambiguity).
21. Label Walmart dataset as "Synthetic Walmart-style benchmark" everywhere.
22. Verify forecast detail with P10/P50/P90 band, simulator slider, SHAP panel.
"""

import io
import os
import re
import sys
from pathlib import Path
import pytest
import requests

BASE_URL = os.getenv("BACKEND_URL", "http://localhost:8000")
REPO_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_DIR / "backend-gateway"))
# Imported so the assertion below tracks the configured threshold instead of
# silently drifting away from it.
from app.auth import LOGIN_MAX_FAILURES  # noqa: E402


@pytest.fixture(scope="module")
def analyst_token():
    res = requests.post(f"{BASE_URL}/auth/login", json={"email": "analyst@retail.ai", "password": "analyst123"})
    assert res.status_code == 200, f"Analyst login failed: {res.text}"
    return res.json()["access_token"]


@pytest.fixture(scope="module")
def manager_token():
    res = requests.post(f"{BASE_URL}/auth/login", json={"email": "manager@retail.ai", "password": "manager123"})
    assert res.status_code == 200, f"Manager login failed: {res.text}"
    return res.json()["access_token"]


def test_analyst_forbidden_on_approval_endpoints(analyst_token):
    """Item 19: Analyst gets 403 on every manager-only write, and there is no bulk path left.

    The "Bulk Approve All Pending" button and its `/recommendations/bulk-approve`
    route were removed: approving the whole queue in one click took the human
    out of human-in-the-loop review (and would have waved BEV-02 through
    despite its beta +/- 1 SE rule resolving it to Hold). Asserting 404 here
    means the route cannot quietly come back unauthenticated.
    """
    headers = {"Authorization": f"Bearer {analyst_token}"}

    # 1. Per-item decision endpoint still exists and is manager-gated
    res_dec = requests.post(
        f"{BASE_URL}/recommendations/1/decision",
        json={"decision": "approved"},
        headers=headers
    )
    assert res_dec.status_code == 403, f"Expected 403 Forbidden for analyst, got {res_dec.status_code}"
    assert "Manager role required" in res_dec.json().get("detail", "")

    # 2. Bulk approve route must not exist at all — for any role
    res_bulk = requests.post(
        f"{BASE_URL}/recommendations/bulk-approve",
        json={"objective": "margin"},
        headers=headers
    )
    assert res_bulk.status_code == 404, (
        f"bulk-approve must be removed (404), got {res_bulk.status_code}. "
        "Re-adding it would bypass per-item review."
    )

    # 3. The replacement batch operation (regenerate from the optimizer) is gated too
    res_regen = requests.post(f"{BASE_URL}/recommendations/regenerate", headers=headers)
    assert res_regen.status_code == 403, f"Expected 403 for analyst on regenerate, got {res_regen.status_code}"
    assert "Manager role required" in res_regen.json().get("detail", "")


def test_manager_allowed_on_recommendation_endpoints(manager_token):
    """Item 19: Manager can decide per item and regenerate; the bulk route stays gone."""
    headers = {"Authorization": f"Bearer {manager_token}"}

    # 1. Per-item decision allowed for the manager role
    res_dec = requests.post(
        f"{BASE_URL}/recommendations/1/decision",
        json={"decision": "approved"},
        headers=headers
    )
    assert res_dec.status_code == 200, f"Manager decision failed: {res_dec.text}"

    # 2. Bulk approve must be 404 even for a manager — no one gets it
    res_bulk = requests.post(
        f"{BASE_URL}/recommendations/bulk-approve",
        json={"objective": "margin"},
        headers=headers
    )
    assert res_bulk.status_code == 404, (
        f"bulk-approve must not exist for the manager either, got {res_bulk.status_code}"
    )

    # 3. Regenerate replaces the queue with optimizer output (manager only)
    res_regen = requests.post(f"{BASE_URL}/recommendations/regenerate", headers=headers)
    assert res_regen.status_code == 200, f"Manager regenerate failed: {res_regen.text}"
    body = res_regen.json()
    assert body.get("generated", 0) > 0, f"Regenerate produced no rows: {body}"
    assert body.get("failed") == [], f"Some SKUs failed to regenerate: {body.get('failed')}"

    # 4. Every PENDING row's stated beta must be the fitted one from
    # elasticity.json. Scope note: decided rows are now permanent history
    # (price_decisions) and are deliberately kept by regeneration; a decided
    # row may legitimately carry a pre-optimizer seed reason. Actionable
    # (pending) rows must all be optimizer-built, so that is what we pin.
    # Regression guard: elasticity_for used to return a fabricated (-1.0, 0.1)
    # whenever the active dataset's elasticity file was missing that SKU, and
    # the queue then rendered ten confident "hold ... (beta=-1.00 +/- 0.10)"
    # rows that were indistinguishable from real fits. It now returns None and
    # the row lands in `failed` instead, but this pins the value either way.
    fitted = requests.get(f"{BASE_URL}/elasticity", headers=headers).json().get("skus", {})
    for row in requests.get(f"{BASE_URL}/recommendations?status=pending", headers=headers).json():
        m = re.search(r"beta=(-?\d+\.\d{4})\+/-", row.get("reason", ""))
        assert m, f"reason is missing its beta audit tag: {row.get('reason')}"
        want = fitted.get(row["sku"], {}).get("beta_shrunk", fitted.get(row["sku"], {}).get("beta"))
        assert want is None or abs(float(m.group(1)) - float(want)) < 1e-4, (
            f"{row['sku']} states beta={m.group(1)} but elasticity.json fits {want}"
        )
        assert m.group(1) != "-1.0000", f"{row['sku']} is carrying the fabricated default beta"


def test_walmart_dataset_labeled_synthetic_benchmark_everywhere(analyst_token):
    """Item 21: Walmart dataset labeled 'Synthetic Walmart-style benchmark' in dataset metadata, overview, and navbar."""
    headers = {"Authorization": f"Bearer {analyst_token}"}
    curr_ds = requests.get(f"{BASE_URL}/dataset/current", headers=headers).json()
    assert curr_ds.get("active_dataset") == "walmart"
    assert curr_ds.get("name") == "Synthetic Walmart-style benchmark"

    kpis = requests.get(f"{BASE_URL}/kpis", headers=headers).json()
    assert kpis.get("active_dataset") == "Synthetic Walmart-style benchmark"

    overview = requests.get(f"{BASE_URL}/mining/overview", headers=headers).json()
    assert overview.get("dataset") == "Synthetic Walmart-style benchmark"


def test_forecast_p10_p50_p90_and_shap_explainability(analyst_token):
    """Item 22: Forecast detail endpoint returns P10/P50/P90 prediction interval and SHAP feature attribution."""
    headers = {"Authorization": f"Bearer {analyst_token}"}
    res = requests.post(
        f"{BASE_URL}/forecast",
        json={"sku": "WMT-GRO-01", "store_id": 1, "horizon_days": 14},
        headers=headers
    )
    assert res.status_code == 200, f"Forecast request failed: {res.text}"
    data = res.json()
    assert "forecast" in data
    assert len(data["forecast"]) == 14
    for point in data["forecast"]:
        assert "date" in point
        assert "p10" in point
        assert "p50" in point
        assert "p90" in point
        assert point["p10"] <= point["p50"] <= point["p90"], f"Invalid interval: {point}"

    assert "feature_importance" in data
    assert len(data["feature_importance"]) > 0
    top_feature = data["feature_importance"][0]
    assert "feature" in top_feature
    assert "importance_pct" in top_feature
    assert "label" in top_feature


def test_upload_studio_warnings_on_omitted_cost_and_slash_dates(manager_token):
    """Item 20: Upload Studio detects missing cost and date format ambiguity, issuing explicit warnings."""
    headers = {"Authorization": f"Bearer {manager_token}"}

    # Create sample CSV without cost column and with slash dates
    csv_content = (
        "date,sku,store_id,units_sold,price\n"
        "05/02/2021,SKU-A,1,10,15.99\n"
        "05/03/2021,SKU-A,1,12,15.99\n"
        "05/04/2021,SKU-A,1,14,15.99\n"
    )
    files = {"file": ("test_sales.csv", io.BytesIO(csv_content.encode("utf-8")), "text/csv")}
    res = requests.post(f"{BASE_URL}/dataset/upload", files=files, headers=headers)
    assert res.status_code == 200, f"Upload failed: {res.text}"
    report = res.json()
    assert "warnings" in report
    warnings_text = " ".join(report["warnings"])
    assert "Cost column was omitted" in warnings_text
    assert "slash separators" in warnings_text

    # Switch back to Walmart benchmark
    switch_res = requests.post(f"{BASE_URL}/dataset/switch", json={"source": "walmart"}, headers=headers)
    assert switch_res.status_code == 200
    assert switch_res.json()["name"] == "Synthetic Walmart-style benchmark"


def test_login_is_throttled_after_repeated_failures():
    """Item 19b: /auth/login stops accepting guesses, per (email, client).

    Nothing else in the stack rate-limits and a JWT is minted for 12 hours, so
    an unthrottled login endpoint was an unlimited password oracle. The probe
    uses a non-existent address on purpose: a lockout must never be able to
    lock a real account out from under its owner.
    """
    probe = "throttle-probe@retail.ai"
    guess = {"email": probe, "password": "definitely-not-the-password"}

    statuses = [requests.post(f"{BASE_URL}/auth/login", json=guess).status_code for _ in range(LOGIN_MAX_FAILURES)]
    assert statuses == [401] * LOGIN_MAX_FAILURES, f"expected {LOGIN_MAX_FAILURES} clean 401s, got {statuses}"

    locked = requests.post(f"{BASE_URL}/auth/login", json=guess)
    assert locked.status_code == 429, f"expected 429 after {LOGIN_MAX_FAILURES} failures, got {locked.status_code}: {locked.text}"
    assert locked.headers.get("Retry-After"), "429 must tell the client when to retry"
    assert "seconds" in locked.json()["detail"], locked.text

    # The counter is keyed per account, so a valid sign-in still works.
    ok = requests.post(
        f"{BASE_URL}/auth/login",
        json={"email": "analyst@retail.ai", "password": "analyst123"},
    )
    assert ok.status_code == 200, f"unrelated account was throttled: {ok.text}"


def test_analyst_cannot_replace_the_shared_dataset(analyst_token):
    headers = {"Authorization": f"Bearer {analyst_token}"}
    assert requests.post(f"{BASE_URL}/dataset/switch", json={"source": "walmart"}, headers=headers).status_code == 403
    files = {"file": ("sample.csv", b"date,sku,store_id,units_sold,price\n", "text/csv")}
    assert requests.post(f"{BASE_URL}/dataset/upload", files=files, headers=headers).status_code == 403

"""Quick-upload mode: ingest the csv and predict with the model that is
already trained — no minutes-long mining sweep, no stale artifacts from the
dataset the upload replaced.

POST /dataset/upload now takes mode=quick (default) | full:

  quick  validate/clean/ingest + reuse the saved base model + fit only the
         log-log elasticity the optimizer needs. Nothing from the PREVIOUS
         company dataset survives in data/mining/company/ — a stale backtest
         must never be presented as this dataset's result.
  full   the original pipeline: run_mining (STL, K-Means, Isolation Forest,
         Apriori, backtests) + a freshly trained pooled base model.

Model REUSE itself (dataset A's artifact serving dataset B) is pinned
deterministically by tests/test_model_store.py; the forecasting service reads
the production database, so cross-container forecast assertions cannot see
scratch-only skus and are deliberately not made here.
"""

import io
import json
import os
import random
from pathlib import Path

import requests

BASE_URL = os.getenv("BACKEND_URL", "http://localhost:8000")
REPO = Path(__file__).resolve().parents[1]
MINING_COMPANY = REPO / "data_test" / "mining" / "company"

LOGIN = {"email": "manager@retail.ai", "password": "manager123"}


def _csv(rows_per_sku: int = 60, n_skus: int = 5) -> str:
    """Small but statistically real dataset: 60 days, price variation that is
    not degenerate (dow cycle + noise), promo days, so the panel elasticity
    fit has something to identify."""
    rnd = random.Random(7)
    lines = [
        "date,sku,store_id,units_sold,price,cost,promo,holiday,temp,"
        "competitor_price,inventory,basket_id"
    ]
    for d in range(rows_per_sku):
        date = f"2025-{1 + (d // 28):02d}-{1 + (d % 28):02d}"
        for s in range(n_skus):
            sku = f"QK-SKU-{s + 1}"
            price = round(10 + s + 2 * ((d % 7) / 6) + rnd.uniform(-0.5, 0.5), 2)
            promo = 1 if d % 9 == 0 else 0
            eff = price * (0.9 if promo else 1.0)
            units = max(1, int(round(30 * (12.0 / eff) ** 1.1 + rnd.uniform(-3, 3))))
            lines.append(
                f"{date},{sku},1,{units},{price},{round(price * 0.6, 2)},{promo},0,"
                f"24.0,{round(price * 1.05, 2)},{rnd.randint(20, 200)},B{d:03d}{s}"
            )
    return "\n".join(lines)


def _upload(headers, text: str, filename: str, mode: str | None = None):
    url = f"{BASE_URL}/dataset/upload"
    if mode is not None:
        url += f"?mode={mode}"
    return requests.post(
        url,
        files={"file": (filename, io.BytesIO(text.encode("utf-8")), "text/csv")},
        headers=headers,
    )


def test_quick_upload_predicts_with_saved_model():
    token = requests.post(f"{BASE_URL}/auth/login", json=LOGIN)
    assert token.status_code == 200, token.text
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}

    # Seed a sentinel backtest belonging to the dataset this upload REPLACES.
    # Quick mode must not let it survive and pose as the new dataset's result.
    MINING_COMPANY.mkdir(parents=True, exist_ok=True)
    (MINING_COMPANY / "backtest_report.json").write_text(
        json.dumps({"dataset": "STALE-SENTINEL"})
    )

    csv_text = _csv()
    res = _upload(headers, csv_text, "quick_suite.csv")
    assert res.status_code == 200, res.text
    report = res.json()

    # Ingest + saved-model prediction path, not the training pipeline.
    assert report["training_mode"] == "quick"
    assert report["model_version"], "a trained model must be reused or trained once"
    assert report["rows_ingested"] == 300
    assert report["skus_count"] == 5
    assert report["anomalies_detected"] is None, (
        "no anomaly scan ran in quick mode — reporting 0 would claim a clean scan"
    )

    # The replaced dataset's artifacts are gone; only fresh elasticity remains.
    assert not (MINING_COMPANY / "backtest_report.json").exists(), (
        "stale backtest from the previous dataset survived a quick upload"
    )
    elast_file = MINING_COMPANY / "elasticity.json"
    assert elast_file.is_file(), "quick mode must fit the optimizer's elasticity"
    skus_elast = json.loads(elast_file.read_text()).get("skus") or {}
    assert len(skus_elast) >= 5, "per-SKU betas expected for every sku in the csv"

    # The API agrees: no evaluation report to show, live elasticity present.
    scorecard = requests.get(
        f"{BASE_URL}/evaluation/scorecard", headers=headers
    ).json()
    assert scorecard.get("dataset") == "No evaluation report found"
    live = requests.get(f"{BASE_URL}/elasticity", headers=headers).json()
    assert live.get("skus")

    # Approval queue: either it was built from the quick elasticity, or the
    # upload says plainly why it could not. (In this compose topology the
    # pricing service reads the PRODUCTION database, so scratch-only skus
    # cannot be priced end-to-end — optimize-price 404s and every sku lands
    # in regen["failed"], which must surface as a warning, never silence.)
    recs = requests.get(
        f"{BASE_URL}/recommendations", params={"status": "pending"}, headers=headers
    ).json()
    assert isinstance(recs, list)
    queue_populated = any(
        str(r.get("sku", "")).startswith("QK-SKU-") for r in recs
    )
    reported = any(
        "could not be priced" in w or "Approval queue" in w
        for w in report["warnings"]
    )
    assert queue_populated or reported, (
        "quick upload must populate the approval queue or explain why it could not"
    )


def test_full_mode_still_runs_the_training_pipeline():
    headers_resp = requests.post(f"{BASE_URL}/auth/login", json=LOGIN)
    assert headers_resp.status_code == 200, headers_resp.text
    headers = {"Authorization": f"Bearer {headers_resp.json()['access_token']}"}

    res = _upload(headers, _csv(), "quick_suite_full.csv", mode="full")
    assert res.status_code == 200, res.text
    report = res.json()
    assert report["training_mode"] == "full"
    # An integer count means run_mining actually reported scan results.
    assert isinstance(report["anomalies_detected"], int)
    assert report["model_version"], "full mode trains and saves a fresh base model"

    # An unknown mode is rejected before any work happens.
    bad = _upload(headers, _csv(), "bad_mode.csv", mode="sideways")
    assert bad.status_code == 400
    assert "mode" in bad.text

    # Leave the suite's default state (walmart benchmark active) for later tests.
    switch = requests.post(
        f"{BASE_URL}/dataset/switch", json={"source": "walmart"}, headers=headers
    )
    assert switch.status_code == 200, switch.text

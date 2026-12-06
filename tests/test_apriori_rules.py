"""Regression tests for Apriori association rules.

Background: fact_sales has no basket/transaction identifier, so
run_apriori_association_rules() used to return [] unconditionally — every
association_rules.csv on disk was header-only and the UI rendered
"Basket data not available" even though Apriori is a documented feature.

The fix reconstructs presence baskets per store-day (a SKU counts as present
only when its units exceed its own series median) so lift can deviate from 1.0.
These tests lock that behaviour in.

Lift arithmetic in the fixtures below is worked out in comments so a future
change to the filters can be checked against a known expected result.
"""
import os
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(ROOT / 'data' / 'regression.sqlite').resolve()}")
sys.path.insert(0, str(ROOT / "backend-gateway"))

from app.mining.run_mining import (  # noqa: E402
    _presence_baskets,
    _rules_from_baskets,
    run_apriori_association_rules,
)


def _synthetic_sales(n_days: int = 240, n_stores: int = 4) -> pd.DataFrame:
    """SKU-A/B spike together, SKU-C spikes on the opposite days.

    Per 60-day block, days 0-29 are the "high" phase:
      A = 200 (high) / 50  -> median 125, elevated on the 120 high days
      B = 150 (high) / 40  -> median  95, elevated on the 120 high days
      C = 180 (low)  / 30  -> median 105, elevated on the 120 low days
      D = 100 + d%3 -> median 101, elevated only when d%3==2 (80 days)
    """
    rows = []
    for store in range(1, n_stores + 1):
        for d in range(n_days):
            day = pd.Timestamp("2020-01-01") + pd.Timedelta(days=d)
            high = (d % 60) < 30
            for sku, units in (
                ("SKU-A", 200.0 if high else 50.0),
                ("SKU-B", 150.0 if high else 40.0),
                ("SKU-C", 180.0 if not high else 30.0),
                ("SKU-D", 100.0 + (d % 3)),
            ):
                rows.append({
                    "store_id": store,
                    "sale_date": day,
                    "sku": sku,
                    "units_sold": units,
                })
    return pd.DataFrame(rows)


def test_presence_baskets_keep_every_store_day_as_denominator():
    df = _synthetic_sales()
    baskets = _presence_baskets(df)

    # One basket per store-day, including days where nothing was elevated.
    # Dropping those would bias co-occurrence upward and collapse lift to 1.0.
    assert len(baskets) == df["store_id"].nunique() * df["sale_date"].nunique()
    assert all(isinstance(b, list) for b in baskets)

    flat = {sku for b in baskets for sku in b}
    assert {"SKU-A", "SKU-B", "SKU-C", "SKU-D"} <= flat

    a_days = sum(1 for b in baskets if "SKU-A" in b)
    total = len(baskets)
    # Median threshold: elevated on ~half the days, never all of them.
    assert 0.4 * total < a_days < 0.6 * total


def test_presence_baskets_missing_columns_returns_empty():
    assert _presence_baskets(pd.DataFrame({"sku": ["A"], "units_sold": [1.0]})) == []
    assert _presence_baskets(pd.DataFrame()) == []


def test_rules_from_baskets_apply_lift_and_confidence_filters():
    # 105 baskets:
    #   50x [A,B]  10x [A]  10x [B]  30x []  4x [A,C]  1x [C]
    # A=64, B=60, C=5
    #   (A,B): supp 0.476, lift = 0.476/(0.610*0.571) = 1.37 -> kept
    #          conf_A = 50/64 = 0.78 >= 0.15          -> kept
    #   (A,C): lift = 0.038/(0.610*0.048) = 1.31 > 1.05 but
    #          conf_A = 4/64 = 0.06 < 0.15            -> dropped by confidence
    baskets = (
        [["A", "B"]] * 50
        + [["A"]] * 10
        + [["B"]] * 10
        + [[]] * 30
        + [["A", "C"]] * 4
        + [["C"]]
    )
    rules = _rules_from_baskets(baskets, "test")

    assert len(rules) == 1, "confidence filter must drop the (A,C) rule"
    assert {(r["item_a"], r["item_b"]) for r in rules} == {("A", "B")}
    for r in rules:
        assert r["lift"] > 1.05
        assert r["confidence"] >= 0.15
        assert r["rule_type"] == "test"
        assert set(r) == {"item_a", "item_b", "support", "confidence", "lift", "rule_type"}


def test_rules_from_baskets_rejects_tiny_samples():
    assert _rules_from_baskets([["A", "B"]], "test") == []


def test_run_apriori_produces_rules_without_a_transaction_id():
    df = _synthetic_sales()
    assert "basket_id" not in df.columns and "transaction_id" not in df.columns

    rules = run_apriori_association_rules(df)
    assert rules, "reconstructed baskets must yield at least one rule"

    # A and B co-elevate on all 120 high days; C never overlaps them.
    #   total baskets = 4 stores x 240 days = 960
    #   supp(A,B) = 480/960 = 0.5, supp(A) = supp(B) = 0.5
    #   lift = 0.5 / (0.5 * 0.5) = 2.0
    assert rules[0]["item_a"] == "SKU-A"
    assert rules[0]["item_b"] == "SKU-B"
    assert rules[0]["lift"] > 1.05

    pairs = {(r["item_a"], r["item_b"]) for r in rules}
    assert ("SKU-A", "SKU-C") not in pairs and ("SKU-C", "SKU-A") not in pairs, (
        "anti-correlated pair must never surface as a complement rule"
    )
    assert all(r["rule_type"] == "Reconstructed Demand Basket" for r in rules)


def test_run_apriori_prefers_a_real_transaction_id_when_present():
    # 100 baskets: 60x [X,Y]  10x [X,Z]... arranged so X=75, Y=75, Z=25
    #   (X,Y): supp 0.60, lift = 0.60/(0.75*0.75) = 1.07 -> kept
    #   (X,Z): lift = 0.15/(0.75*0.25) = 0.80            -> dropped
    plan = (
        [("X", "Y")] * 60
        + [("X", "Z")] * 15
        + [("Y",)] * 15
        + [("Z",)] * 10
    )
    rows = []
    for basket_id, skus in enumerate(plan):
        for sku in skus:
            rows.append({
                "transaction_id": f"T{basket_id}",
                "store_id": 1,
                "sale_date": "2020-01-01",
                "sku": sku,
                "units_sold": 1.0,
            })
    df = pd.DataFrame(rows)

    rules = run_apriori_association_rules(df)
    assert rules, "real transaction IDs must take the genuine-basket path"
    assert all(r["rule_type"] == "Market Basket Bundle" for r in rules)
    assert {(r["item_a"], r["item_b"]) for r in rules} == {("X", "Y")}


def test_on_disk_association_rules_files_share_the_csv_schema():
    expected = {"item_a", "item_b", "support", "confidence", "lift", "rule_type"}
    files = list((ROOT / "data" / "mining").rglob("association_rules.csv"))
    assert files, "expected at least one association_rules.csv artifact"
    for f in files:
        header = set(pd.read_csv(f, nrows=0).columns)
        assert header == expected, f"{f} schema drifted: {header}"

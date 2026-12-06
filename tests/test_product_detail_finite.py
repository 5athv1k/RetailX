"""FIX 10: the product-detail endpoint must never emit a non-finite float.

Starlette serializes JSON with allow_nan=False, so a single NaN or ±Infinity
anywhere in the response turns the whole document into a 500 — and the detail
page (frontend/app/products/[sku]/page.tsx:66) has no .catch on that fetch,
so the page hangs on its spinner forever.

Artifacts are sanitized at write time (FIX 8, run_mining.json_safe); FIX 10
is the read-time twin: `finite_json` walks the entire response dict —
elasticity values from elasticity.json AND database floats from fact_sales —
and replaces anything non-finite with None. `finite_or_none` does the same
job for the /products list, where the old `v == v` check rejected NaN but
still let ±Infinity through.
"""

import json
import math
import os
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(ROOT / 'data' / 'regression.sqlite').resolve()}")
sys.path.insert(0, str(ROOT / "backend-gateway"))

import app.main as main  # noqa: E402
from app.main import finite_json, finite_or_none  # noqa: E402


# ---------------------------------------------------------------- helpers

def _non_finite_values(obj):
    """Collect every non-finite float in a nested structure."""
    found = []
    if isinstance(obj, dict):
        for v in obj.values():
            found += _non_finite_values(v)
    elif isinstance(obj, list):
        for v in obj:
            found += _non_finite_values(v)
    elif isinstance(obj, float) and not math.isfinite(obj):
        found.append(obj)
    return found


def _fake_execute_factory(product_row, history_rows):
    def fake_execute(sql, params, as_dict=True):
        if "dim_product" in sql:
            return [dict(product_row, sku=params[0], store_id=params[1])]
        if "fact_sales" in sql:
            return [dict(x) for x in history_rows]
        raise AssertionError(f"unexpected SQL in test: {sql}")
    return fake_execute


def _call_detail(monkeypatch, tmp_path, sku, cluster, elasticity_file, history_rows):
    (tmp_path / "elasticity.json").write_text(json.dumps(elasticity_file))
    monkeypatch.setattr(main, "get_active_mining_dir", lambda: tmp_path)
    monkeypatch.setattr(
        main, "execute",
        _fake_execute_factory(
            {"cluster": cluster, "list_price": 9.99, "base_cost": 5.0, "brand": "TestCo"},
            history_rows,
        ),
    )
    return main.product_detail(sku, 1)


# ------------------------------------------------------- scalar / walker

def test_finite_or_none_rejects_non_finite():
    assert finite_or_none(float("nan")) is None
    assert finite_or_none(float("inf")) is None
    assert finite_or_none(float("-inf")) is None
    assert finite_or_none(None) is None
    assert finite_or_none("not a number") is None


def test_finite_or_none_keeps_finite_values():
    assert finite_or_none(-1.5) == -1.5
    assert finite_or_none(7) == 7.0
    assert finite_or_none(0) == 0.0


def test_finite_json_recurses_into_nested_structures():
    payload = {
        "beta": float("nan"),
        "se": float("inf"),
        "outer": {"inner": [1.0, float("-inf"), "keep-me", None, 3],
                  "note": "+inf%"},
        "rows": [{"price": float("nan"), "units": 2}],
        "ints": 42,
        "flag": True,
    }
    cleaned = finite_json(payload)
    assert cleaned["beta"] is None
    assert cleaned["se"] is None
    assert cleaned["outer"]["inner"] == [1.0, None, "keep-me", None, 3]
    assert cleaned["outer"]["note"] == "+inf%"      # strings are not our target
    assert cleaned["rows"][0]["price"] is None
    assert cleaned["rows"][0]["units"] == 2
    assert cleaned["ints"] == 42 and cleaned["flag"] is True
    assert _non_finite_values(cleaned) == []


def test_finite_json_preserves_dates_and_finite_floats():
    d = date(2011, 1, 29)
    cleaned = finite_json({"sale_date": d, "price": 9.99})
    assert cleaned["sale_date"] == d               # FastAPI encodes dates itself
    assert cleaned["price"] == 9.99


# ------------------------------------------------- endpoint-level behavior

POISONED_SKU = {
    "skus": {
        "SKU-NAN": {"beta_shrunk": float("nan"), "std_error": float("inf")},
        "SKU-OK": {"beta_shrunk": -1.5, "std_error": 0.2},
    },
    "clusters": {
        "1": {"beta": -2.5, "std_error": 0.3},
        "9": {"beta": float("nan"), "std_error": 0.1},
    },
}

HISTORY_NEWEST_FIRST = [
    # product_detail relies on SQL ORDER BY sale_date DESC: row 0 is newest,
    # and current_price/inventory come from history[-1] after the reversal.
    {"sale_date": date(2016, 4, 24), "units_sold": 1, "price": float("nan"),
     "promo": 0, "holiday": 0, "competitor_price": 9.5, "inventory": 100},
    {"sale_date": date(2016, 4, 23), "units_sold": 2, "price": 9.99,
     "promo": 0, "holiday": 0, "competitor_price": 9.5, "inventory": 98},
]


def test_detail_nan_artifact_returns_nulls_not_500(monkeypatch, tmp_path):
    r = _call_detail(monkeypatch, tmp_path, "SKU-NAN", 1, POISONED_SKU,
                     HISTORY_NEWEST_FIRST)
    assert isinstance(r, dict)                     # no exception == no 500
    assert r["elasticity"] is None
    assert r["elasticity_std_error"] is None
    assert _non_finite_values(r) == []             # whole document is clean


def test_detail_nan_database_floats_are_null_too(monkeypatch, tmp_path):
    r = _call_detail(monkeypatch, tmp_path, "SKU-NAN", 1, POISONED_SKU,
                     HISTORY_NEWEST_FIRST)
    # current_price comes from the newest row, which we poisoned with NaN —
    # this is the DB-sourced hole the artifact-only checks would miss.
    assert r["current_price"] is None
    assert r["history"][-1]["price"] is None
    assert r["history"][0]["price"] == 9.99        # finite history preserved


def test_detail_finite_values_pass_through(monkeypatch, tmp_path):
    r = _call_detail(monkeypatch, tmp_path, "SKU-OK", 1, POISONED_SKU,
                     HISTORY_NEWEST_FIRST)
    assert r["elasticity"] == -1.5
    assert r["elasticity_std_error"] == 0.2


def test_detail_cluster_fallback_is_sanitized(monkeypatch, tmp_path):
    # SKU absent from the elasticity file → cluster estimate is used.
    r = _call_detail(monkeypatch, tmp_path, "SKU-OTHER", 1, POISONED_SKU,
                     HISTORY_NEWEST_FIRST)
    assert r["elasticity"] == -2.5                 # finite cluster value kept

    r_bad = _call_detail(monkeypatch, tmp_path, "SKU-OTHER", 9, POISONED_SKU,
                         HISTORY_NEWEST_FIRST)
    assert r_bad["elasticity"] is None             # poisoned cluster → null
    assert r_bad["elasticity_std_error"] == 0.1    # finite sibling kept as-is


def test_endpoint_wiring_static_guard():
    """The detail handler must end with the full-response sanitizer."""
    source = (ROOT / "backend-gateway" / "app" / "main.py").read_text()
    assert "return finite_json(r)" in source
    assert "def _num(" not in source               # old NaN-only check removed

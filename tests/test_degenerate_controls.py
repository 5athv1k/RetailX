"""FIX 9: degenerate controls are dropped, degenerate fits are rejected.

Custom-dataset uploads fill ``temp`` with a single value (24.0) and copy
``price`` into ``competitor_price``. In the elasticity regressions that made
the design matrix rank-deficient. statsmodels never raises on that — it fits
through the singularity with a pseudo-inverse and hands back an arbitrary
coefficient split (observed |beta| ~ 1e8, which then overflowed
``price_ratio ** beta`` in the pricing service) or a NaN cluster-robust SE
(which then failed ``json`` serialization and excluded the SKU from the
queue).

Three layers of defense, one test each:
  1. ``usable_controls`` filters unidentifiable columns *before* the fit;
  2. ``_fit_or_none`` discards any fit that still warns or goes non-finite;
  3. the regression sites fall back to the no-controls estimate.
"""

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(ROOT / 'data' / 'regression.sqlite').resolve()}")
sys.path.insert(0, str(ROOT / "backend-gateway"))

from app.mining.run_mining import (  # noqa: E402
    _fit_or_none,
    ln_p_fit_is_finite,
    usable_controls,
)


def _panel(n=60, seed=7):
    rng = np.random.default_rng(seed)
    idx = np.arange(n)
    return pd.DataFrame({
        "ln_q": 4.0 - 1.5 * np.log(10 + rng.normal(0, 0.5, n)) + rng.normal(0, 0.1, n),
        "ln_p": np.log(10 + rng.normal(0, 0.5, n)),
        "promo": rng.integers(0, 2, n).astype(float),
        "holiday": rng.integers(0, 2, n).astype(float),
        "temp": np.full(n, 24.0),                      # upload default: constant
        "ln_comp": np.log(10 + rng.normal(0, 0.5, n)),  # competitor noise
        "groups": idx % 6,
    })


def test_constant_control_is_dropped():
    df = _panel()
    kept = usable_controls(df, ["promo", "holiday", "temp", "ln_comp"])
    assert "temp" not in kept          # zero variance → unidentifiable
    assert "promo" in kept
    assert "holiday" in kept
    assert "ln_comp" in kept            # noisy competitor is fine


def test_price_collinear_competitor_is_dropped():
    df = _panel()
    df["ln_comp"] = df["ln_p"]          # upload default: competitor_price == price
    kept = usable_controls(df, ["promo", "ln_comp"])
    assert "ln_comp" not in kept        # collinear with ln_p → dropped
    assert "promo" in kept


def test_promo_collinear_with_two_level_price_is_dropped():
    # The per-series anomaly model's failure mode: a series whose price only
    # ever takes the promo price and the regular price.
    n = 40
    promo = (np.arange(n) % 2).astype(float)
    df = pd.DataFrame({
        "ln_q": 3.0 + rng_normal(n),
        "ln_p": np.log(np.where(promo == 1, 8.0, 10.0)),
        "promo": promo,
    })
    assert "promo" not in usable_controls(df, ["promo"])


def rng_normal(n):
    return np.random.default_rng(3).normal(0, 0.1, n)


def test_missing_candidate_is_skipped_not_raised():
    df = _panel()
    assert usable_controls(df, ["promo", "does_not_exist"]) == ["promo"]


def test_rank_deficient_fit_is_discarded():
    n = 40
    promo = (np.arange(n) % 2).astype(float)
    ln_p = np.log(np.where(promo == 1, 8.0, 10.0))  # ln_p = f(promo) exactly
    df = pd.DataFrame({
        "ln_q": 3.0 - 1.2 * ln_p + rng_normal(n),
        "ln_p": ln_p,
        "promo": promo,
        "groups": np.arange(n) % 5,
    })
    bad = _fit_or_none(smf, "ln_q ~ ln_p + promo", df, df["groups"])
    assert bad is None                  # SingularMatrixWarning → discarded
    good = _fit_or_none(smf, "ln_q ~ ln_p", df, df["groups"])
    assert good is not None             # clean design still fits
    assert ln_p_fit_is_finite(good)


def test_fit_none_and_garbage_are_not_finite():
    assert ln_p_fit_is_finite(None) is False
    assert ln_p_fit_is_finite(object()) is False


def test_constant_price_series_yields_no_fit():
    # FOODS_3_051 was priced 1.98 for all five years: std(ln_p) ~ 5e-14 of
    # float noise. The slope explodes (|beta| ~ 1e12, SE ~ 1e18 — finite, so
    # the ordinary checks pass) and the pricing service then dies on
    # (ratio) ** (beta ± se). No price movement → no elasticity estimate.
    df = _panel()
    df["ln_p"] = np.log(1.98)                       # exactly one price
    assert _fit_or_none(smf, "ln_q ~ ln_p + promo", df, df["groups"]) is None

    df["ln_p"] = np.log(1.98) + np.arange(len(df)) * 1e-14  # float-noise "movement"
    assert _fit_or_none(smf, "ln_q ~ ln_p", df, df["groups"]) is None


def test_clean_design_fits_and_passes_finite_check():
    df = _panel()
    m = _fit_or_none(
        smf, "ln_q ~ ln_p + promo + holiday + ln_comp", df, df["groups"]
    )
    assert m is not None
    assert ln_p_fit_is_finite(m)


def test_holdout_features_and_missing_dates_cannot_change_origin_forecast():
    from app.mining.run_mining import _forecast_at_origin

    history = pd.DataFrame([
        ("2025-01-01", 20, 10, 0, 0, 25, 11),
        ("2025-01-03", 999, 999, 1, 1, 99, 999),
    ], columns=["sale_date", "units_sold", "price", "promo", "holiday", "temp", "competitor_price"])
    history["sale_date"] = pd.to_datetime(history["sale_date"])

    class LagModel:
        def predict(self, rows):
            assert rows[["price", "promo", "holiday", "temp", "competitor_price"]].iloc[0].tolist() == [10, 0, 0, 25, 11]
            return rows["lag1"].to_numpy() + 1

    result = _forecast_at_origin(
        history, LagModel(), pd.Timestamp("2025-01-02"), pd.DatetimeIndex(["2025-01-03"])
    )
    assert result.iloc[0].to_dict() == {"xgb": 22.0, "baseline": 20.0}



def test_identical_product_profiles_form_one_cluster():
    from app.mining.run_mining import run_kmeans_clustering

    rows = pd.DataFrame([
        {"sku": sku, "sale_date": day, "units_sold": 20, "price": 10}
        for sku in ("A", "B", "C") for day in ("2025-01-01", "2025-01-02")
    ])
    table, score, count, _ = run_kmeans_clustering(rows, update_db=False)
    assert count == 1
    assert score == 0
    assert table["cluster"].tolist() == [1, 1, 1]

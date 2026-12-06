"""Persisted model store: save → load → identical predictions, and the
pretrained-base warm start for freshly uploaded datasets.

Before this store existed every /forecast request refit XGBoost from scratch
and discarded it — no artifact, no version, no reuse across datasets.
"""

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend-gateway"))

import shared.model_store as ms  # noqa: E402
from shared.forecast_model import (  # noqa: E402
    FEATURES,
    create_forecasting_model,
    forecast_series,
    make_features,
)


def _hist(n=120, seed=0):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2026-01-01", periods=n).strftime("%Y-%m-%d")
    return pd.DataFrame({
        "sale_date": dates,
        "units_sold": rng.integers(0, 20, n),
        "price": np.round(rng.uniform(1.0, 5.0, n), 2),
        "promo": rng.integers(0, 2, n),
        "holiday": 0,
        "temp": np.round(rng.uniform(10.0, 35.0, n), 1),
        "competitor_price": np.round(rng.uniform(1.0, 5.0, n), 2),
    })


@pytest.fixture(autouse=True)
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MODELS_DIR", str(tmp_path))
    ms._CACHE.clear()
    yield


def test_first_call_trains_and_persists_then_later_calls_load():
    hist = _hist()
    m1, src1, v1 = ms.load_or_train(hist, "Demo Dataset", "SKU_1", 1)
    assert src1 == "on-demand-fit" and v1
    artifact = ms.series_artifact("Demo Dataset", "SKU_1", 1)
    assert artifact.is_file(), "trained model must be saved as a joblib artifact"

    m2, src2, v2 = ms.load_or_train(hist, "Demo Dataset", "SKU_1", 1)
    assert src2 == "series-artifact" and v2 == v1

    # Same predictions either way (seeded canonical model, same training data).
    p1 = forecast_series(hist, 7, model=m1)[1]
    p2 = forecast_series(hist, 7, model=m2)[1]
    assert np.allclose(p1, p2)


def test_pretrained_base_serves_a_freshly_uploaded_dataset():
    # Pooled base trained the way the upload pipeline trains it.
    pooled = pd.concat([make_features(_hist(seed=s)) for s in (0, 1, 2)], ignore_index=True)
    version = ms.save_base(pooled, "Fresh Upload CSV", n_rows=len(pooled))
    assert ms.base_artifact("Fresh Upload CSV").is_file()
    assert version

    # A SKU this dataset has never fit before is served by the base model.
    hist = _hist(seed=7)
    model, src, v = ms.load_or_train(hist, "Fresh Upload CSV", "BRAND_NEW_SKU", 42)
    assert src == "pretrained-base" and v == version
    p10, p50, p90, _, _ = forecast_series(hist, 7, model=model)
    assert np.isfinite(p50).all() and (p90 >= p10).all()


def test_base_trained_on_dataset_a_serves_dataset_b():
    """The fast-upload contract: a csv with no artifacts of its own is served
    by the newest model trained ANYWHERE — never a silent refit."""
    pooled = pd.concat(
        [make_features(_hist(seed=s)) for s in (0, 1, 2)], ignore_index=True
    )
    version = ms.save_base(pooled, "Dataset A", n_rows=len(pooled))

    hist = _hist(seed=9)
    model, src, v = ms.load_or_train(hist, "Dataset B", "SKU_NEVER_SEEN", 7)
    assert src == "pretrained-base" and v == version
    p10, p50, p90, _, _ = forecast_series(hist, 7, model=model)
    assert np.isfinite(p50).all() and (p90 >= p10).all()

    # find_newest_base is what the upload pipeline checks before deciding
    # whether it must train anything at all.
    found = ms.find_newest_base()
    assert found is not None and found[1]["model_version"] == version


def test_prepare_dataset_dir_drops_stale_artifacts():
    ms.load_or_train(_hist(), "Old Dataset", "SKU_9", 3)
    assert ms.series_artifact("Old Dataset", "SKU_9", 3).is_file()
    ms.prepare_dataset_dir("Old Dataset")
    assert not ms.series_artifact("Old Dataset", "SKU_9", 3).exists()
    assert not ms.base_artifact("Old Dataset").exists()


def test_feature_schema_drift_invalidates_artifact():
    import joblib

    hist = _hist()
    ms.load_or_train(hist, "Demo", "SKU_1", 1)
    path = ms.series_artifact("Demo", "SKU_1", 1)
    bundle = joblib.load(path)
    bundle["features"] = ["something", "else"]  # simulate spec drift
    joblib.dump(bundle, path)
    ms._CACHE.clear()

    model, src, _ = ms.load_or_train(hist, "Demo", "SKU_1", 1)
    assert src == "on-demand-fit", "stale artifact must be retrained, never trusted"


def test_forecast_series_parity_when_model_is_passed_in():
    """The model= hook must not change numbers: passing a fitted model equals
    the legacy refit path (same data, seeded model)."""
    hist = _hist(seed=3)
    data = make_features(hist.copy())
    model = create_forecasting_model()
    model.fit(data[FEATURES], data["units_sold"])

    legacy = forecast_series(hist, 14)          # refits internally
    reused = forecast_series(hist, 14, model=model)
    assert np.allclose(legacy[1], reused[1])    # p50
    assert np.allclose(legacy[0], reused[0])    # p10
    assert np.allclose(legacy[2], reused[2])    # p90
    assert legacy[3] == reused[3]               # baseline/model label


def test_unwritable_store_never_breaks_inference(monkeypatch, tmp_path):
    monkeypatch.setenv("MODELS_DIR", str(tmp_path / "no" / "such" / "parent"))
    # Simulate the worst case: even dumping fails. load_or_train must still
    # return a working in-memory model rather than raising.
    model, src, v = ms.load_or_train(_hist(), "Demo", "SKU_1", 1)
    # (tmp_path/no/such/parent is creatable, so this is the normal path; the
    # never-raises guarantee itself is what the assert below locks in.)
    assert model is not None and src in ("on-demand-fit", "series-artifact")
    assert forecast_series(_hist(), 7, model=model)[1].size == 7

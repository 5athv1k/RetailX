"""Persisted demand-model artifact store (joblib).

Previously every /forecast request refit XGBoost from scratch and discarded
it: no saved model, no version, no reuse. This module keeps trained models
as joblib artifacts under MODELS_DIR (default /data/models, bind-mounted
into every service) in three tiers, cheapest first:

  1. series artifact   {root}/{dataset}/{sku}__store{id}.joblib
                       exact per-series fit, written on first inference or
                       whenever the store is refreshed by an upload/switch
  2. pretrained base   {root}/{dataset}/base_demand_model.joblib
                       one pooled fit produced at upload/switch time. This is
                       what lets a FRESHLY UPLOADED csv get predictions before
                       its own series models exist — train once, reuse across
                       datasets. When THIS dataset has no base of its own,
                       the newest base saved for ANY dataset serves it
                       (see find_newest_base), so a quick upload never
                       refits a model that is already trained.
  3. on-demand fit     train this series now and persist it as tier 1

Contract: load_or_train NEVER raises — a missing/corrupt/feature-drifted
artifact falls through to the next tier, because inference must not die on a
stale file. Bundles carry the canonical feature list; a mismatch invalidates
the artifact automatically.
"""

import os
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

# path -> (mtime_ns, model, version); survives across requests per worker
_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()


def _root() -> Path:
    # Read at call time (not import time) so tests can point it at a tmp dir.
    return Path(os.getenv("MODELS_DIR", "/data/models"))


def _slug(dataset: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(dataset).lower()).strip("_") or "default"


def series_artifact(dataset: str, sku: str, store_id: int) -> Path:
    return _root() / _slug(dataset) / f"{sku}__store{store_id}.joblib"


def base_artifact(dataset: str) -> Path:
    return _root() / _slug(dataset) / "base_demand_model.joblib"


def prepare_dataset_dir(dataset: str) -> None:
    """Fresh dataset lifecycle: drop this dataset's stale artifacts."""
    d = _root() / _slug(dataset)
    with _CACHE_LOCK:
        for k in [k for k in _CACHE if k.startswith(str(d))]:
            _CACHE.pop(k, None)
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)


def find_newest_base():
    """Newest valid pooled base artifact across ALL datasets.

    Returns (path, bundle) or None, newest mtime first. This is what makes
    "just upload a csv and predict with the model we already trained" work:
    the first forecast after a quick ingest is served by the last model
    anyone trained instead of refitting from scratch. Feature-schema drift
    invalidates bundles inside _load_bundle, so a stale-format artifact is
    skipped automatically. Never raises.
    """
    try:
        candidates = sorted(
            _root().glob("*/base_demand_model.joblib"),
            key=lambda p: p.stat().st_mtime_ns,
            reverse=True,
        )
    except Exception:
        return None
    for path in candidates:
        bundle = _load_bundle(path)
        if bundle is not None:
            return path, bundle
    return None


def _version() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _dump_atomic(bundle: dict, path: Path) -> str:
    import joblib
    from shared.forecast_model import FEATURES

    bundle = dict(bundle)
    bundle.setdefault("features", list(FEATURES))
    bundle.setdefault("model_version", _version())
    bundle.setdefault("trained_at", datetime.now(timezone.utc).isoformat())
    try:
        import xgboost
        bundle.setdefault("xgboost_version", xgboost.__version__)
    except Exception:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    joblib.dump(bundle, tmp)
    os.replace(tmp, path)  # atomic: a killed container never leaves a torn file
    return bundle["model_version"]


def _load_bundle(path: Path):
    """Return a valid bundle or None. Never raises."""
    try:
        import joblib
        from shared.forecast_model import FEATURES

        if not path.is_file():
            return None
        mtime = path.stat().st_mtime_ns
        with _CACHE_LOCK:
            hit = _CACHE.get(str(path))
        if hit is not None and hit[0] == mtime:
            return {"model": hit[1], "model_version": hit[2], "_cached": True}
        bundle = joblib.load(path)
        if bundle.get("features") != list(FEATURES):
            return None  # spec drift: this artifact is stale by definition
        with _CACHE_LOCK:
            _CACHE[str(path)] = (mtime, bundle["model"], bundle.get("model_version"))
        return bundle
    except Exception:
        return None


def _fit_one_series(hist):
    """Fit the canonical model on one raw series. Returns (model, n_rows) or (None, 0)."""
    from shared.forecast_model import FEATURES, create_forecasting_model, make_features

    data = make_features(hist.copy())
    if len(data) < 30:
        return None, len(data)
    model = create_forecasting_model()
    model.fit(data[FEATURES], data["units_sold"])
    return model, len(data)


def save_series(model, dataset: str, sku: str, store_id: int, n_rows: int) -> str:
    from shared.forecast_model import FEATURES

    return _dump_atomic(
        {
            "model": model,
            "kind": "series",
            "dataset": str(dataset),
            "sku": sku,
            "store_id": store_id,
            "n_rows": int(n_rows),
        },
        series_artifact(dataset, sku, store_id),
    )


def save_base(pooled_features, dataset: str, n_rows: int = None) -> str:
    """Train + persist the pooled pretrained-base model for a dataset.

    `pooled_features` is a DataFrame already passed through make_features
    across many series (concatenated). Called by the upload/switch pipeline.
    """
    from shared.forecast_model import FEATURES, create_forecasting_model

    if len(pooled_features) < 30:
        raise ValueError("not enough pooled rows to train a base model")
    model = create_forecasting_model()
    model.fit(pooled_features[FEATURES], pooled_features["units_sold"])
    return _dump_atomic(
        {
            "model": model,
            "kind": "base",
            "dataset": str(dataset),
            "n_rows": int(n_rows if n_rows is not None else len(pooled_features)),
            "note": "pooled fit across series; warm-starts forecasts for newly uploaded datasets",
        },
        base_artifact(dataset),
    )


def load_or_train(hist, dataset: str, sku: str, store_id: int, *, reuse_saved_model=True):
    """Resolve the forecasting model for one series.

    Returns (model_or_None, source, model_version) where source is one of
    "series-artifact" | "pretrained-base" | "on-demand-fit"
    | "insufficient-history". Never raises.
    """
    try:
        bundle = _load_bundle(series_artifact(dataset, sku, store_id))
        if bundle is not None:
            return bundle["model"], "series-artifact", bundle.get("model_version")

        bundle = _load_bundle(base_artifact(dataset))
        if bundle is not None:
            return bundle["model"], "pretrained-base", bundle.get("model_version")

        # Cross-dataset reuse: no base for THIS dataset yet — serve the newest
        # base saved anywhere rather than refitting. This is the fast-upload
        # contract: ingest the csv, predict with the already-trained model.
        found = find_newest_base() if reuse_saved_model else None
        if found is not None:
            _, bundle = found
            return bundle["model"], "pretrained-base", bundle.get("model_version")

        model, n_rows = _fit_one_series(hist)
        if model is None:
            return None, "insufficient-history", None
        version = save_series(model, dataset, sku, store_id, n_rows)
        return model, "on-demand-fit", version
    except Exception:
        # Absolute last resort: serve from an in-memory fit so the request
        # still succeeds even if the store directory is unwritable.
        try:
            model, _ = _fit_one_series(hist)
            return model, ("on-demand-fit" if model is not None else "insufficient-history"), None
        except Exception:
            return None, "insufficient-history", None

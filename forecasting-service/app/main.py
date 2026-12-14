from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
import json
import numpy as np
import pandas as pd
from .db import query
from .model import forecast_series, get_model_config, load_or_train

app = FastAPI(title="Demand Forecasting Service", version="2.0.0")


def _active_dataset() -> tuple[str, bool]:
    """Name of the active dataset — scopes which saved model artifacts apply."""
    try:
        rows = query("SELECT value FROM app_settings WHERE key='dataset_meta'")
        if rows:
            meta = json.loads(rows[0]["value"])
            if revision := meta.get("mining_revision"):
                return revision, meta.get("training_mode") == "quick"
            if name := meta.get("name"):
                return str(name), True
    except Exception:
        pass
    return "default", True


def _model_label() -> str:
    """Identity of the shipped blend, built from the same config the model was
    fitted with — this endpoint used to hardcode "70% + 30%" after the blend
    had been re-tuned to pure XGBoost, misreporting what produced the number."""
    weights = get_model_config()["blend_weights"]
    w_xgb = weights.get("xgboost", 1.0)
    w_base = weights.get("seasonal_baseline", 0.0)
    if w_xgb == 1.0:
        return "XGBoost (weight=1.00, baseline excluded)"
    return f"XGBoost ({w_xgb:.0%}) + Baseline ({w_base:.0%}) Ensemble"

class ForecastBody(BaseModel):
    sku: str
    store_id: int
    horizon_days: int = Field(default=14, ge=7, le=30)

class BacktestBody(BaseModel):
    sku: str
    store_id: int
    test_days: int = Field(default=14, ge=7, le=30)

@app.get("/health")
def health():
    return {"status": "ok", "service": "forecasting", "version": "2.0.0"}

@app.post("/forecast")
def forecast(body: ForecastBody):
    rows = query(
        "SELECT sale_date, SUM(units_sold) AS units_sold, AVG(price) AS price, MAX(promo) AS promo, MAX(holiday) AS holiday, AVG(temp) AS temp, AVG(competitor_price) AS competitor_price FROM fact_sales WHERE sku=? AND store_id=? GROUP BY sale_date ORDER BY sale_date",
        (body.sku, body.store_id),
    )
    if not rows:
        raise HTTPException(404, "SKU/store series not found")
    df = pd.DataFrame([dict(r) for r in rows])
    # Load the persisted model (series artifact -> pretrained base) instead of
    # refitting per request; trains + saves once on first sight of a series.
    dataset, reuse_saved_model = _active_dataset()
    model, model_source, model_version = load_or_train(
        df, dataset, body.sku, body.store_id, reuse_saved_model=reuse_saved_model
    )
    p10, p50, p90, baseline, explainability = forecast_series(df, body.horizon_days, model=model)
    last = pd.to_datetime(df.sale_date.iloc[-1])
    out = []
    for i in range(body.horizon_days):
        d = last + pd.Timedelta(days=i + 1)
        out.append({
            "date": d.strftime("%Y-%m-%d"),
            "p10": round(float(p10[i]), 2),
            "p50": round(float(p50[i]), 2),
            "p90": round(float(p90[i]), 2)
        })
    return {
        "sku": body.sku,
        "store_id": body.store_id,
        "horizon_days": body.horizon_days,
        "baseline": baseline,
        "model": _model_label(),
        "model_source": model_source,
        "model_version": model_version,
        "forecast": out,
        "feature_importance": explainability
    }

@app.post("/backtest")
def run_backtest(body: BacktestBody):
    rows = query(
        "SELECT sale_date, SUM(units_sold) AS units_sold, AVG(price) AS price, MAX(promo) AS promo, MAX(holiday) AS holiday, AVG(temp) AS temp, AVG(competitor_price) AS competitor_price FROM fact_sales WHERE sku=? AND store_id=? GROUP BY sale_date ORDER BY sale_date",
        (body.sku, body.store_id),
    )
    if not rows:
        raise HTTPException(404, "Series not found")
    df = pd.DataFrame([dict(r) for r in rows])
    cutoff = max(60, len(df) - body.test_days)
    train = df.iloc[:cutoff]
    test = df.iloc[cutoff:cutoff + body.test_days]
    p10, p50, p90, _, _ = forecast_series(train, len(test))
    a = test.units_sold.to_numpy(float)
    p = np.array(p50)
    wape = float(np.sum(np.abs(a - p)) / max(np.sum(np.abs(a)), 1e-9) * 100)
    mape = float(np.mean(np.abs((a - p) / np.maximum(a, 1))) * 100)
    inside_interval = int(np.sum((a >= np.array(p10)) & (a <= np.array(p90))))
    coverage_pct = round(inside_interval / max(len(a), 1) * 100, 1)

    return {
        "sku": body.sku,
        "store_id": body.store_id,
        "test_days": len(a),
        "WAPE_%": round(wape, 2),
        "MAPE_%": round(mape, 2),
        "interval_coverage_p10_p90_%": coverage_pct,
        "target_coverage_%": 80.0
    }

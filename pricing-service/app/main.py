import os
import json
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from .db import query
from .http_client import post_json
from .model import elasticity, optimize, simulate, generate_sensitivity_curve

app = FastAPI(title="Dynamic Pricing Service", version="2.0.0")
FORECAST_URL = os.getenv("FORECAST_SERVICE_URL", "http://localhost:8001")

def get_sku_elasticity(sku: str) -> tuple[float, float]:
    """Single source of truth: read canonical per-SKU shrunk beta and SE from elasticity.json."""
    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    for cand in [data_dir / "mining" / "walmart" / "elasticity.json", data_dir / "mining" / "elasticity.json"]:
        if cand.exists():
            try:
                d = json.loads(cand.read_text())
                if sku in d.get("skus", {}):
                    s_info = d["skus"][sku]
                    return float(s_info.get("beta_shrunk", s_info.get("beta", -1.0))), float(s_info.get("std_error", 0.1))
            except Exception:
                pass
    return -1.0, 0.1

class Constraints(BaseModel):
    min_price: float
    max_price: float

class Body(BaseModel):
    sku: str
    store_id: int
    objective: Literal["revenue", "margin", "clearance"] = "revenue"
    constraints: Constraints
    elasticity: float | None = None
    elasticity_std_error: float | None = None
    # Display currency for the reason text. The gateway sends the app's
    # active symbol (INR by default) so the two services never disagree.
    currency_symbol: str = "₹"

class SimBody(BaseModel):
    sku: str
    store_id: int
    price: float = Field(gt=0)
    forecasted_demand: float = Field(gt=0)
    current_price: float = Field(gt=0)
    cost: float = Field(gt=0)
    elasticity: float | None = None
    elasticity_std_error: float | None = None

@app.get("/health")
def health():
    return {"status": "ok", "service": "pricing", "version": "2.0.0"}

@app.post("/optimize-price")
def optimize_price(body: Body):
    p = query(
        "SELECT p.base_cost, (SELECT fs.price FROM fact_sales fs WHERE fs.sku=p.sku AND fs.store_id=? ORDER BY fs.sale_date DESC LIMIT 1) current_price, (SELECT fs.inventory FROM fact_sales fs WHERE fs.sku=p.sku AND fs.store_id=? ORDER BY fs.sale_date DESC LIMIT 1) inventory, p.list_price FROM dim_product p WHERE p.sku=?",
        (body.store_id, body.store_id, body.sku)
    )
    if not p:
        raise HTTPException(404, "SKU not found")
    p = dict(p[0])
    current = float(p["current_price"] or p["list_price"])
    cost = float(p["base_cost"])
    inventory = float(p["inventory"] or 0)

    # Use single source of truth for elasticity: per-SKU shrunk beta + SE
    if body.elasticity is not None:
        e = float(body.elasticity)
        e_se = float(body.elasticity_std_error or 0.1)
    else:
        e, e_se = get_sku_elasticity(body.sku)

    try:
        forecast_response = post_json(
            f"{FORECAST_URL}/forecast",
            {"sku": body.sku, "store_id": body.store_id, "horizon_days": 7},
        )
        forecast = float(forecast_response["forecast"][0]["p50"])
    except Exception as ex:
        raise HTTPException(502, f"Forecast dependency unavailable: {ex}")

    rp, rd, rr, rm, reason, rev_lift, mg_lift = optimize(
        current, cost, forecast, e, body.objective,
        body.constraints.min_price, body.constraints.max_price, inventory,
        elasticity_se=e_se, currency_symbol=body.currency_symbol
    )

    # Sensitivity curve across price range
    sensitivity = generate_sensitivity_curve(
        current, cost, forecast, e,
        body.constraints.min_price, body.constraints.max_price, steps=21
    )

    return {
        "sku": body.sku,
        "store_id": body.store_id,
        "objective": body.objective,
        "elasticity": round(e, 4),
        "elasticity_std_error": round(e_se, 4),
        "recommended_price": round(rp, 2),
        "expected_demand": round(rd, 2),
        "expected_revenue": round(rr, 2),
        "expected_margin": round(rm, 2),
        "expected_revenue_lift_pct": rev_lift,
        "expected_margin_lift_pct": mg_lift,
        "reason": reason,
        "sensitivity_curve": sensitivity
    }

@app.post("/simulate-price")
def simulate_price(body: SimBody):
    if body.elasticity is not None:
        e = float(body.elasticity)
        e_se = float(body.elasticity_std_error or 0.1)
    else:
        e, e_se = get_sku_elasticity(body.sku)
    demand, revenue, margin = simulate(body.current_price, body.cost, body.forecasted_demand, e, body.price)

    base_d, base_rev, base_mg = simulate(body.current_price, body.cost, body.forecasted_demand, e, body.current_price)
    rev_lift_pct = round(((revenue - base_rev) / max(base_rev, 1e-6)) * 100, 2)
    mg_lift_pct = round(((margin - base_mg) / max(abs(base_mg), 1e-6)) * 100, 2)

    demand_change_pct = round(((demand - base_d) / max(base_d, 1e-6)) * 100, 2)

    return {
        "sku": body.sku,
        "store_id": body.store_id,
        "elasticity": round(e, 4),
        "elasticity_std_error": round(e_se, 4),
        "price": round(body.price, 2),
        "expected_demand": round(demand, 2),
        "expected_revenue": round(revenue, 2),
        "expected_margin": round(margin, 2),
        "base_demand": round(base_d, 2),
        "base_revenue": round(base_rev, 2),
        "base_margin": round(base_mg, 2),
        "demand_change_pct": demand_change_pct,
        "revenue_lift_pct": rev_lift_pct,
        "margin_lift_pct": mg_lift_pct
    }

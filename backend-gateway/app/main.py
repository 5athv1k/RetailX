import json
import sqlite3
import logging
import math
import os
from pathlib import Path
from typing import Literal
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from .auth import (
    clear_login_failures,
    current_user,
    login,
    login_lockout_remaining,
    record_login_failure,
    require_manager,
)
from .http_client import post_json
from .db import connect, execute, init_db, placeholder, scalar
from .settings import CORS_ORIGINS, PRODUCTION
from .dataset_manager import (
    DatasetOperationBusy,
    get_active_dataset,
    active_currency_symbol,
    generate_sample_company_csv,
    process_company_dataset_upload,
    switch_to_walmart_benchmark,
    switch_to_m5_dataset
)
from .recommendation_engine import (
    get_active_mining_dir,
    price_guardrails as _price_guardrails,
    regenerate_recommendations as _regenerate_recommendations,
)

logger = logging.getLogger("retailx.upload")
# Uvicorn only configures its own loggers, so without a root handler a
# logger.exception() here would vanish. Upload failures need their traceback
# somewhere a human will actually look.
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

app = FastAPI(title="Retail Demand & Dynamic Pricing API", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=not PRODUCTION,
    allow_methods=["*"],
    allow_headers=["*"],
    # Without this the browser hides X-Total-Count from JS on a cross-origin
    # call, and the catalog cannot show how many rows exist behind the page.
    expose_headers=["X-Total-Count"],
)

FORECAST_URL = os.getenv("FORECAST_SERVICE_URL", "http://localhost:8001")
PRICING_URL = os.getenv("PRICING_SERVICE_URL", "http://localhost:8002")
DATA_DIR = Path(os.getenv("DATA_DIR", "/data" if Path("/data").exists() else Path(__file__).resolve().parents[2] / "data"))
MINING_DIR = DATA_DIR / "mining"

# Upload bounds. `UploadFile.read()` with no argument buffers the whole body
# in memory, so an unauthenticated-size POST could pin the container; reading
# limit+1 bytes is the only way to bound that while still accepting chunked
# bodies that carry no Content-Length.
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_UPLOAD_SUFFIXES = (".csv", ".xlsx", ".xls")


# A single NaN or ±Infinity anywhere in a response turns the whole document
# invalid: Starlette serializes JSON with allow_nan=False, so the endpoint
# 500s and every page that awaited it hangs on a spinner. Mining artifacts are
# sanitized at write time (run_mining.json_safe); these two helpers apply the
# same rule at read time — defense in depth against stale or hand-edited
# artifact files and against non-finite floats arriving from the database.
def finite_or_none(v):
    """Scalar: the value as a float when finite, otherwise None."""
    if isinstance(v, (int, float)) and math.isfinite(float(v)):
        return float(v)
    return None


def finite_json(obj):
    """Recursively replace non-finite floats with None; pass all other types through."""
    if isinstance(obj, dict):
        return {k: finite_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [finite_json(v) for v in obj]
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    return obj

class LoginBody(BaseModel):
    email: str
    password: str

class ForecastBody(BaseModel):
    sku: str
    store_id: int
    horizon_days: int = Field(default=14, ge=7, le=30)

class OptimizeBody(BaseModel):
    sku: str
    store_id: int
    objective: Literal["revenue", "margin", "clearance"] = "revenue"
    min_price: float | None = None
    max_price: float | None = None
    elasticity: float | None = None
    elasticity_std_error: float | None = None

class SimulateBody(BaseModel):
    sku: str
    store_id: int
    price: float = Field(gt=0)
    weekly: bool = False

class RecommendationBody(OptimizeBody):
    scenario_price: float | None = Field(default=None, gt=0)


class DecisionBody(BaseModel):
    decision: Literal["approved", "rejected", "overridden"]
    override_price: float | None = None

class SwitchDatasetBody(BaseModel):
    source: Literal["walmart", "company", "m5"]

@app.on_event("startup")
def startup():
    init_db()

@app.get("/health")
def health():
    return {"status": "ok", "service": "backend-gateway", "version": "2.0.0"}

# --- AUTH ---
@app.post("/auth/login")
def auth_login(body: LoginBody, request: Request):
    """Sign in, throttled per (email, client) pair.

    Without this the endpoint was an unlimited password oracle: nothing else
    in the stack rate-limits, and JWTs are minted for 12 hours on success.
    """
    client = request.client.host if request.client else "unknown"
    key = f"{body.email.strip().lower()}@{client}"

    waiting = login_lockout_remaining(key)
    if waiting is not None:
        seconds = max(1, int(waiting + 0.999))
        raise HTTPException(
            429,
            f"Too many failed sign-in attempts. Try again in {seconds} seconds.",
            headers={"Retry-After": str(seconds)},
        )

    try:
        result = login(body.email, body.password)
    except HTTPException as exc:
        if exc.status_code == 401:
            record_login_failure(key)
        raise
    clear_login_failures(key)
    return result

@app.get("/auth/me")
def me(user=Depends(current_user)):
    return user

# --- DATASET MANAGEMENT & UPLOAD ---
@app.get("/stores")
def stores(user=Depends(current_user)):
    """Stores that actually carry sales in the active dataset.

    The catalog used to hardcode eight store names, which both hid stores 9-10
    of the benchmark and labelled an uploaded company dataset with Walmart
    supercenters it does not have.
    """
    rows = execute(
        """
        SELECT s.store_id, s.name, s.city, s.region, COUNT(f.id) AS sales_rows
        FROM dim_store s
        JOIN fact_sales f ON f.store_id = s.store_id
        GROUP BY s.store_id, s.name, s.city, s.region
        ORDER BY s.store_id
        """,
        (),
        True,
    )
    return [dict(r) for r in rows]

@app.get("/dataset/current")
def dataset_current(user=Depends(current_user)):
    return get_active_dataset()

@app.get("/dataset/template-csv")
def dataset_template_csv():
    csv_content = generate_sample_company_csv()
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="company_sales_template.csv"'}
    )

@app.post("/dataset/upload")
async def dataset_upload(
    file: UploadFile = File(...),
    mode: str = "quick",
    user=Depends(require_manager),
):
    """Upload company dataset (CSV/Excel).

    mode="quick" (default): ingest the file and predict with the demand
    model that is already trained — seconds, no mining/refit sweep.
    mode="full": re-run the complete pipeline (mining, clustering,
    backtests, model retraining) — minutes.
    """
    if mode not in ("quick", "full"):
        raise HTTPException(400, "mode must be 'quick' or 'full'.")
    # Bounded read: stop at limit+1 so an oversized body never fully lands in RAM.
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            413,
            f"File is larger than the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB upload limit."
        )
    if not content:
        raise HTTPException(400, "Uploaded file is empty (0 bytes).")

    filename = (file.filename or "").strip()
    if not filename.lower().endswith(ALLOWED_UPLOAD_SUFFIXES):
        raise HTTPException(
            400,
            f"Unsupported file type for '{filename}'. Expected "
            f"{', '.join(ALLOWED_UPLOAD_SUFFIXES)}."
        )

    try:
        # run_in_threadpool: the ETL + mining + training is minutes of CPU
        # work. Called directly from this async endpoint it blocked the
        # event loop, freezing /health (Docker marked the container
        # unhealthy), the navbar, and every other page for the whole run —
        # the upload UI then looked permanently stuck on step 4.
        # In a threadpool worker the app stays fully responsive, and the
        # dataset-op lock still serializes upload vs benchmark restore.
        return await run_in_threadpool(process_company_dataset_upload, content, filename, mode)
    except DatasetOperationBusy as e:
        # Another upload or a benchmark restore is mid-flight; overlapping
        # them makes the later-finishing one silently overwrite the other.
        raise HTTPException(409, str(e))
    except ValueError as e:
        # Our own validation messages are safe and useful to the uploader.
        raise HTTPException(400, f"Dataset processing error: {e}")
    except Exception as e:
        # Previously every failure surfaced as HTTP 400 "list index out of
        # range" with no traceback anywhere, which is how a real bug hid for
        # several rounds. Log it in full, tell the client what kind of failure
        # it was, and do not pretend malformed input caused it.
        logger.exception("Unhandled error while processing upload %r", filename)
        raise HTTPException(
            500,
            f"Dataset processing failed unexpectedly ({type(e).__name__}). "
            "The full traceback is in the server logs."
        )

@app.post("/dataset/switch")
def dataset_switch(body: SwitchDatasetBody, user=Depends(require_manager)):
    if body.source == "walmart":
        try:
            return switch_to_walmart_benchmark()
        except DatasetOperationBusy as e:
            raise HTTPException(409, str(e))
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(500, f"Error switching to Walmart benchmark: {e}")
    elif body.source == "m5":
        try:
            return switch_to_m5_dataset()
        except DatasetOperationBusy as e:
            raise HTTPException(409, str(e))
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(500, f"Error switching to Real M5 Walmart dataset: {e}")
    else:
        return {"status": "ok", "message": "Company dataset is currently active."}

# --- CATALOG ---
@app.get("/products")
def products(
    response: Response,
    search: str | None = None,
    store_id: int | None = None,
    cluster: int | None = None,
    limit: int = 100,
    offset: int = 0,
    user=Depends(current_user)
):
    sql = """
        SELECT p.sku, p.name, p.category, p.cluster, p.base_cost, p.list_price, s.store_id, s.name store_name,
        COALESCE((SELECT fs.price FROM fact_sales fs WHERE fs.sku=p.sku AND fs.store_id=s.store_id ORDER BY fs.sale_date DESC LIMIT 1), p.list_price) current_price,
        COALESCE((SELECT fs.inventory FROM fact_sales fs WHERE fs.sku=p.sku AND fs.store_id=s.store_id ORDER BY fs.sale_date DESC LIMIT 1), 0) inventory
        FROM dim_product p CROSS JOIN dim_store s
    """
    params = []
    cond = []
    if search:
        cond.append("(LOWER(p.sku) LIKE ? OR LOWER(p.name) LIKE ? OR LOWER(p.category) LIKE ?)")
        v = f"%{search.lower()}%"
        params += [v, v, v]
    if store_id:
        cond.append("s.store_id=?")
        params.append(store_id)
    if cluster:
        cond.append("p.cluster=?")
        params.append(cluster)
    if cond:
        sql += " WHERE " + " AND ".join(cond)

    # Count before paginating: the header lets the catalog show "of N" instead
    # of silently presenting a capped page as if it were the whole catalog.
    count_sql = "SELECT COUNT(*) AS total FROM dim_product p CROSS JOIN dim_store s"
    if cond:
        count_sql += " WHERE " + " AND ".join(cond)
    total = int(scalar(execute(placeholder(count_sql), list(params), True), "total", 0))
    response.headers["X-Total-Count"] = str(total)

    page_limit = min(max(limit, 1), 250)
    page_offset = max(offset, 0)
    sql += " ORDER BY p.cluster ASC, p.sku ASC, s.store_id ASC LIMIT ? OFFSET ?"
    params += [page_limit, page_offset]

    rows = execute(placeholder(sql), params, True)

    # Load canonical elasticity data from active dataset mining directory
    mining_dir = get_active_mining_dir()
    elast_file = mining_dir / "elasticity.json"
    skus_elast = {}
    clusters_elast = {}
    if elast_file.exists():
        try:
            ed = json.loads(elast_file.read_text())
            skus_elast = ed.get("skus", {})
            clusters_elast = ed.get("clusters", {})
        except Exception:
            pass

    result = []
    for raw in rows:
        r = dict(raw)
        spark = execute(
            placeholder("""
                SELECT sale_date, SUM(units_sold) AS daily_units
                FROM fact_sales WHERE sku=? AND store_id=?
                GROUP BY sale_date ORDER BY sale_date DESC LIMIT 14
            """),
            (r["sku"], r["store_id"]),
            True
        )
        # Reverse to chronological order; pad left with zeros to always give 14 slots
        daily = [float(x["daily_units"]) for x in reversed(spark)]
        r["sparkline"] = ([0.0] * (14 - len(daily))) + daily

        # Single source of truth for elasticity: per-SKU shrunk beta + SE.
        # Missing or non-finite estimates report as null — never the fabricated
        # (-1.0, 0.1) that made an unfitted SKU render as "β = -1.00 (±0.10)",
        # indistinguishable from a real fit, and never ±Infinity, which the
        # old `v == v` check let through and which 500s the whole list.
        sku_info = skus_elast.get(r["sku"])
        sku_beta = finite_or_none(sku_info.get("beta_shrunk", sku_info.get("beta"))) if sku_info else None
        if sku_beta is not None:
            r["elasticity"] = sku_beta
            r["elasticity_std_error"] = finite_or_none(sku_info.get("std_error"))
        else:
            c_info = clusters_elast.get(str(r.get("cluster")))
            if c_info and finite_or_none(c_info.get("beta")) is not None:
                r["elasticity"] = finite_or_none(c_info.get("beta"))
                r["elasticity_std_error"] = finite_or_none(c_info.get("std_error"))
            else:
                r["elasticity"] = None
                r["elasticity_std_error"] = None

        result.append(r)
    return result

@app.get("/products/{sku}/{store_id}")
def product_detail(sku: str, store_id: int, user=Depends(current_user)):
    rows = execute(
        placeholder("SELECT p.*, s.name store_name, s.city, s.region FROM dim_product p CROSS JOIN dim_store s WHERE p.sku=? AND s.store_id=?"),
        (sku, store_id),
        True
    )
    if not rows:
        raise HTTPException(404, "Product/store not found")
    hist = execute(
        placeholder("SELECT sale_date, units_sold, price, promo, holiday, competitor_price, inventory FROM fact_sales WHERE sku=? AND store_id=? ORDER BY sale_date DESC LIMIT 60"),
        (sku, store_id),
        True
    )
    r = dict(rows[0])
    r["history"] = list(reversed([dict(x) for x in hist]))
    if r["history"]:
        r["current_price"] = r["history"][-1]["price"]
        r["inventory"] = r["history"][-1]["inventory"]
        r["competitor_price"] = r["history"][-1]["competitor_price"]

    # Single source of truth for elasticity: per-SKU shrunk beta + SE
    mining_dir = get_active_mining_dir()
    elast_file = mining_dir / "elasticity.json"
    if elast_file.exists():
        try:
            elast_data = json.loads(elast_file.read_text())
            sku_info = elast_data.get("skus", {}).get(sku)
            if sku_info:
                r["elasticity"] = sku_info.get("beta_shrunk", sku_info.get("beta"))
                r["elasticity_std_error"] = sku_info.get("std_error")
            else:
                c_info = elast_data.get("clusters", {}).get(str(r.get("cluster")))
                if c_info:
                    r["elasticity"] = c_info.get("beta")
                    r["elasticity_std_error"] = c_info.get("std_error")
        except Exception:
            pass

    # FIX 10: sanitize the whole document last — artifact values (elasticity,
    # SE) and database floats (history prices) alike. Without this, one NaN
    # beta in a stale elasticity.json made this endpoint 500 and the detail
    # page spin forever, because there is no .catch on that fetch.
    return finite_json(r)

# --- FORECASTING ---
@app.post("/forecast")
def forecast(body: ForecastBody, user=Depends(current_user)):
    try:
        return post_json(f"{FORECAST_URL}/forecast", body.model_dump())
    except Exception as e:
        raise HTTPException(502, f"Forecasting service unavailable: {e}")

# --- PRICING & SIMULATOR ---
# _price_guardrails lives in recommendation_engine.py so the optimizer,
# override validation and the regeneration pass all clamp against one band.
@app.post("/optimize-price")
def optimize(body: OptimizeBody, user=Depends(current_user)):
    p, current, competitor, cost, min_allowed, max_allowed = _price_guardrails(
        body.sku, body.store_id, body.min_price, body.max_price
    )

    # Single elasticity source: per-SKU shrunk beta + SE
    mining_dir = get_active_mining_dir()
    elast_file = mining_dir / "elasticity.json"
    elast_val = body.elasticity if body.elasticity is not None else -1.0
    elast_se = body.elasticity_std_error if body.elasticity_std_error is not None else 0.1
    if body.elasticity is None and elast_file.exists():
        try:
            ed = json.loads(elast_file.read_text())
            s_info = ed.get("skus", {}).get(body.sku)
            if s_info:
                elast_val = float(s_info.get("beta_shrunk", s_info.get("beta", -1.0)))
                elast_se = float(s_info.get("std_error", 0.1))
        except Exception:
            pass

    payload = {
        "sku": body.sku,
        "store_id": body.store_id,
        "objective": body.objective,
        "elasticity": elast_val,
        "elasticity_std_error": elast_se,
        "constraints": {
            "min_price": round(min_allowed, 2),
            "max_price": round(max_allowed, 2)
        },
        # Reason text renders in the app's display currency (INR by default);
        # symbol resolved server-side so the client can't dictate it.
        "currency_symbol": active_currency_symbol(),
    }
    try:
        result = post_json(f"{PRICING_URL}/optimize-price", payload)
    except Exception as e:
        raise HTTPException(502, f"Pricing service unavailable: {e}")

    return {
        **result,
        "current_price": round(current, 2),
        "min_allowed": round(min_allowed, 2),
        "max_allowed": round(max_allowed, 2),
        "competitor_price": round(competitor, 2),
        "base_cost": round(cost, 2),
        "guardrails_applied": ["Cost Floor (+8%)", "Price Jump Cap (±15%)", "Competitor Band", ".99 Ending"]
    }

@app.post("/simulate-price")
def simulate_price(body: SimulateBody, user=Depends(current_user)):
    _, current, competitor, cost, min_allowed, max_allowed = _price_guardrails(body.sku, body.store_id, None, None)
    if body.weekly and not min_allowed <= body.price <= max_allowed:
        # Keeping the current shelf price is always a valid comparison.
        if round(body.price, 2) != round(current, 2):
            raise HTTPException(422, "Proposed price is outside the allowed range.")
    price = body.price if body.weekly else max(min_allowed, min(max_allowed, float(body.price)))

    # Single elasticity source: per-SKU shrunk beta + SE
    mining_dir = get_active_mining_dir()
    elast_file = mining_dir / "elasticity.json"
    elast_val = None
    elast_se = None
    if elast_file.exists():
        try:
            ed = json.loads(elast_file.read_text())
            s_info = ed.get("skus", {}).get(body.sku)
            if s_info:
                elast_val = s_info.get("beta_shrunk", s_info.get("beta"))
                elast_se = s_info.get("std_error")
        except Exception:
            pass
    if elast_val is None:
        # Honest refusal instead of a fabricated β=-1.00: the pricing service
        # has no estimator of its own, and a made-up demand response would
        # render a confident-looking simulation for a SKU that was never fitted.
        raise HTTPException(
            422,
            f"No fitted elasticity for {body.sku} on the active dataset. "
            "Price simulation requires an estimated demand response; run the mining pipeline first."
        )
    elast_val = float(elast_val)

    try:
        forecast_response = post_json(
            f"{FORECAST_URL}/forecast",
            {"sku": body.sku, "store_id": body.store_id, "horizon_days": 7}
        )
        points = forecast_response["forecast"]
        if body.weekly and len(points) != 7:
            raise ValueError("The forecast must contain seven days.")
        forecast_val = sum(float(point["p50"]) for point in points) if body.weekly else float(points[0]["p50"])
        result = post_json(
            f"{PRICING_URL}/simulate-price",
            {
                "sku": body.sku,
                "store_id": body.store_id,
                "price": price,
                "forecasted_demand": forecast_val,
                "current_price": current,
                "cost": cost,
                "elasticity": elast_val,
                "elasticity_std_error": elast_se
            }
        )
    except Exception as e:
        raise HTTPException(502, f"Pricing simulation unavailable: {e}")

    return {
        **result,
        **({
            "forecast_days": points,
            "horizon_days": 7,
            "currency": get_active_dataset()["currency"],
        } if body.weekly else {}),
        "price": round(price, 2),
        "current_price": round(current, 2),
        "min_allowed": round(min_allowed, 2),
        "max_allowed": round(max_allowed, 2),
        "competitor_price": round(competitor, 2),
        "base_cost": round(cost, 2)
    }

# --- RECOMMENDATIONS & APPROVALS ---

def _lift_metrics(p0: float, p1: float, q1: float, beta: float, cost: float, objective: str) -> dict:
    """Single source of truth for recommendation lift arithmetic.

    GET /recommendations (Approvals queue) and GET /kpis (Dashboard
    "Top Opportunities") previously each inlined this formula but read
    `cost` differently: the approvals SELECT omitted `p.base_cost`, so
    `r.get("base_cost", p0 * 0.6)` silently fell back to 60% of the current
    price. That is why GRO-01 Store 1 rendered +13.6% margin lift on
    Approvals and +16.1% on the Dashboard for the identical
    $4.91 -> $5.25 recommendation (revenue lift agreed at +3.6% because it
    does not depend on cost).

    Both endpoints must call this and pass dim_product.base_cost.
    """
    price_ratio = p1 / p0
    denom = price_ratio ** beta
    if denom <= 1e-4 or math.isnan(denom) or math.isinf(denom):
        denom = 1.0
    q0 = q1 / denom if q1 > 0 else 0.1
    r0, r1 = p0 * q0, p1 * q1
    m0, m1 = (p0 - cost) * q0, (p1 - cost) * q1

    if r0 < 0.1:
        rev_lift = ((p1 - p0) / p0) * 100
    else:
        rev_lift = ((r1 - r0) / r0) * 100

    if abs(m0) < 0.1:
        mg_lift = ((p1 - cost) - (p0 - cost)) / max(abs(p0 - cost), 0.01) * 100
    else:
        mg_lift = ((m1 - m0) / abs(m0)) * 100

    rev_lift = max(-100.0, min(150.0, rev_lift))
    mg_lift = max(-100.0, min(150.0, mg_lift))

    return {
        "price_change_pct": round(((p1 - p0) / p0) * 100, 1),
        "revenue_lift_pct": round(rev_lift, 1),
        "margin_lift_pct": round(mg_lift, 1),
        "lift_pct": round(mg_lift if objective == "margin" else rev_lift, 1),
    }


@app.post("/recommendations")
def create_recommendation(body: RecommendationBody, user=Depends(current_user)):
    scenario = None
    if body.scenario_price is None:
        result = optimize(body, user)
        reason = result.get("reason", "Optimizer recommendation")
    else:
        scenario = simulate_price(
            SimulateBody(sku=body.sku, store_id=body.store_id, price=body.scenario_price, weekly=True), user
        )
        result = {
            **scenario,
            "recommended_price": scenario["price"],
            **{key: scenario[key] / 7 for key in ("expected_demand", "expected_revenue", "expected_margin")},
        }
        reason = "Submitted seven-day price scenario"
    sql = """
        INSERT INTO price_recommendations(
            id, sku, store_id, objective, current_price, recommended_price,
            expected_demand, expected_revenue, expected_margin, reason, status, created_by, scenario_snapshot
        )
        VALUES(
            (SELECT COALESCE(MAX(id), 0) + 1 FROM price_recommendations),
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        ) RETURNING id
    """
    vals = (
        body.sku, body.store_id, body.objective,
        result["current_price"], result["recommended_price"],
        result["expected_demand"], result["expected_revenue"],
        result["expected_margin"], reason, "pending", user["email"],
        json.dumps(scenario, allow_nan=False) if scenario else None,
    )
    rows = execute(placeholder(sql), vals, True)
    rec = execute(placeholder("SELECT * FROM price_recommendations WHERE id=?"), (rows[0]["id"] if rows else None,), True)
    return dict(rec[0])

@app.get("/recommendations")
def recommendations(status: str | None = None, user=Depends(current_user), rec_id: int | None = None):
    sql = """
        SELECT r.*, p.name product_name, p.category, p.cluster, p.base_cost
        FROM price_recommendations r
        LEFT JOIN dim_product p ON p.sku = r.sku
        WHERE 1=1
    """
    params = []
    if status == "history":
        sql += " AND r.status<>'pending'"
    elif status and status != "all":
        sql += " AND r.status=?"
        params.append(status)
    if rec_id is not None:
        sql += " AND r.id=?"
        params.append(rec_id)
    sql += " ORDER BY r.decided_at DESC" if status == "history" else " ORDER BY r.created_at DESC"
    sql += ", r.id DESC LIMIT 100"
    raw_recs = [dict(x) for x in execute(placeholder(sql), params, True)]

    # Single source of truth for elasticity: attach per-SKU shrunk beta and SE
    mining_dir = get_active_mining_dir()
    elast_file = mining_dir / "elasticity.json"
    skus_elast = {}
    if elast_file.exists():
        try:
            skus_elast = json.loads(elast_file.read_text()).get("skus", {})
        except Exception:
            pass

    for r in raw_recs:
        snapshot = r.pop("scenario_snapshot", None)
        r["scenario"] = json.loads(snapshot) if snapshot else None
        if r["scenario"]:
            scenario = r["scenario"]
            r.update(
                elasticity=scenario["elasticity"],
                elasticity_std_error=scenario["elasticity_std_error"],
                price_change_pct=round(100 * ((r["override_price"] or scenario["price"]) / scenario["current_price"] - 1), 1),
                revenue_lift_pct=scenario["revenue_lift_pct"],
                margin_lift_pct=scenario["margin_lift_pct"],
                lift_pct=scenario["margin_lift_pct" if r["objective"] == "margin" else "revenue_lift_pct"],
            )
            continue
        s_info = skus_elast.get(r["sku"], {})
        beta = float(s_info.get("beta_shrunk", s_info.get("beta", -1.0)))
        r["elasticity"] = beta
        r["elasticity_std_error"] = float(s_info.get("std_error", 0.1))

        p0 = float(r["current_price"])
        p1 = float(r.get("override_price") or r["recommended_price"])
        q1 = float(r.get("expected_demand", 10.0))
        # p.base_cost is now selected explicitly — before this, the column was
        # absent from the row and cost silently defaulted to 0.6 * current_price.
        cost = float(r.get("base_cost") or (p0 * 0.6))
        obj = r.get("objective", "revenue")

        if p0 > 0 and p1 > 0:
            r.update(_lift_metrics(p0, p1, q1, beta, cost, obj))
        else:
            r["price_change_pct"] = 0.0
            r["lift_pct"] = 0.0
            r["revenue_lift_pct"] = 0.0
            r["margin_lift_pct"] = 0.0

    return raw_recs

@app.post("/recommendations/{rec_id}/decision")
def recommendation_decision(rec_id: int, body: DecisionBody, user=Depends(require_manager)):
    rows = execute(placeholder("SELECT * FROM price_recommendations WHERE id=?"), (rec_id,), True)
    if not rows:
        raise HTTPException(404, "Recommendation not found")
    recommendation = dict(rows[0])
    if recommendation["status"] != "pending":
        raise HTTPException(409, "Recommendation has already been decided")

    override = body.override_price
    if body.decision == "overridden":
        if override is None or override <= 0:
            raise HTTPException(400, "override_price is required for override")
        _, _, _, _, min_allowed, max_allowed = _price_guardrails(recommendation["sku"], int(recommendation["store_id"]), None, None)
        if override < min_allowed or override > max_allowed:
            # Symbol derives from the active dataset's currency (INR — the app
            # displays rupees), never a hardcoded literal.
            _sym = active_currency_symbol()
            raise HTTPException(400, f"Override price must stay within guardrails: {_sym}{min_allowed:.2f} - {_sym}{max_allowed:.2f}")
    else:
        override = None

    conn = connect()
    try:
        updated = execute(
            placeholder("UPDATE price_recommendations SET status=?, decided_by=?, override_price=?, "
                        "decided_at=CURRENT_TIMESTAMP WHERE id=? AND status='pending' RETURNING *"),
            (body.decision, user["email"], override, rec_id), True, conn=conn,
        )
        if not updated:
            raise HTTPException(409, "Recommendation has already been decided")
        # Serialize the legacy MAX(id) allocation on PostgreSQL. SQLite already
        # holds its writer lock after updating the recommendation.
        if not isinstance(conn, sqlite3.Connection):
            execute("LOCK TABLE price_decisions IN SHARE ROW EXCLUSIVE MODE", conn=conn)
        execute(
            placeholder("INSERT INTO price_decisions(id, rec_id, decision, decided_by, decided_at, override_price) "
                        "VALUES((SELECT COALESCE(MAX(id),0)+1 FROM price_decisions), ?, ?, ?, CURRENT_TIMESTAMP, ?)"),
            (rec_id, body.decision, user["email"], override), conn=conn,
        )
        conn.commit()
        return dict(updated[0])
    finally:
        conn.close()


@app.post("/recommendations/regenerate")
def regenerate_recommendations_endpoint(user=Depends(require_manager)):
    """Rebuild the entire queue from the pricing optimizer (manager only).

    This replaces the removed ``/recommendations/bulk-approve`` route.
    Bulk-approving every pending row in one click took the human out of
    human-in-the-loop review; regeneration is the manager-level batch
    operation that belongs in its place.
    """
    return _regenerate_recommendations(user["email"])

# get_active_mining_dir is imported from recommendation_engine (one resolver).

# --- DATA MINING & VIVA EVALUATION ENDPOINTS ---
@app.get("/mining/overview")
def mining_overview(user=Depends(current_user)):
    mining_dir = get_active_mining_dir()
    report_file = mining_dir / "mining_report.json"
    if report_file.exists():
        data = json.loads(report_file.read_text())
        active_ds = get_active_dataset()
        data["dataset"] = active_ds["name"]
        return data
    return {
        "status": "computed",
        "dataset": "Synthetic Walmart-style benchmark",
        "techniques": ["STL Time-Series Decomposition", "K-Means Clustering", "Isolation Forest Anomaly Detection", "Apriori Association Rules"]
    }

@app.get("/mining/stl/{sku}")
def mining_stl(sku: str, user=Depends(current_user)):
    mining_dir = get_active_mining_dir()
    curves_file = mining_dir / "stl_curves.json"
    if curves_file.exists():
        data = json.loads(curves_file.read_text())
        if sku in data:
            return {"sku": sku, "curve": data[sku]}
    return {"sku": sku, "curve": []}

@app.get("/mining/clusters")
def mining_clusters(user=Depends(current_user)):
    mining_dir = get_active_mining_dir()
    clusters_file = mining_dir / "product_clusters.csv"
    if clusters_file.exists():
        import pandas as pd
        df = pd.read_csv(clusters_file)
        return df.to_dict(orient="records")
    return []

@app.get("/elasticity")
def elasticity_table(user=Depends(current_user)):
    mining_dir = get_active_mining_dir()
    elast_file = mining_dir / "elasticity.json"
    if elast_file.exists():
        return json.loads(elast_file.read_text())
    return {"clusters": {}, "skus": {}}

@app.get("/mining/association-rules")
def mining_association_rules(user=Depends(current_user)):
    import pandas as pd
    mining_dir = get_active_mining_dir()
    rules_file = mining_dir / "association_rules.csv"

    if rules_file.exists():
        df = pd.read_csv(rules_file)
        # Filter strictly to lift > 1.0 rules
        if len(df) > 0 and "lift" in df.columns:
            df = df[df["lift"] > 1.0]
            if len(df) > 0:
                return df.to_dict(orient="records")

    # Stored CSV is missing or header-only (mining has not been re-run since
    # association rules gained the reconstructed-basket path). Compute live so
    # the UI never shows an empty tab on a dataset that does have rules.
    rules = _live_association_rules()
    return rules


# Rules computed on demand, memoised by (active dataset, sales count) so the
# 100k-row groupby is not repeated on every page load.
_LIVE_RULES_CACHE: dict = {}


def _live_association_rules() -> list:
    import pandas as pd
    from .mining.run_mining import run_apriori_association_rules

    rows = execute(
        placeholder("SELECT store_id, sale_date, sku, units_sold, basket_id FROM fact_sales"),
        (), True
    )
    if not rows:
        return []

    cache_key = (get_active_dataset().get("active_dataset", "walmart"), len(rows))
    if _LIVE_RULES_CACHE.get("key") == cache_key:
        return _LIVE_RULES_CACHE["rules"]

    df = pd.DataFrame([dict(r) for r in rows])
    rules = run_apriori_association_rules(df)
    _LIVE_RULES_CACHE.clear()
    _LIVE_RULES_CACHE["key"] = cache_key
    _LIVE_RULES_CACHE["rules"] = rules
    return rules


@app.get("/mining/association-rules/control")
def mining_association_rules_control(user=Depends(current_user)):
    """Shuffle-date null result for the Apriori rules.

    Read from the artifact the mining pipeline wrote; fall back to a live
    (memoised) computation so the tab is not blank on a dataset that has not
    been re-mined since this control was added.
    """
    ctrl_file = get_active_mining_dir() / "association_shuffle_control.json"
    if ctrl_file.exists():
        try:
            return json.loads(ctrl_file.read_text())
        except Exception:
            pass
    return _live_shuffle_control()


_LIVE_CONTROL_CACHE: dict = {}


def _live_shuffle_control() -> dict:
    import pandas as pd
    from .mining.run_mining import run_apriori_shuffle_control

    rows = execute(placeholder("SELECT store_id, sale_date, sku, units_sold FROM fact_sales"), (), True)
    if not rows:
        return {"available": False, "reason": "No sales rows for the active dataset."}

    cache_key = (get_active_dataset().get("active_dataset", "walmart"), len(rows))
    if _LIVE_CONTROL_CACHE.get("key") == cache_key:
        return _LIVE_CONTROL_CACHE["control"]

    df = pd.DataFrame([dict(r) for r in rows])
    control = run_apriori_shuffle_control(df)
    _LIVE_CONTROL_CACHE.clear()
    _LIVE_CONTROL_CACHE["key"] = cache_key
    _LIVE_CONTROL_CACHE["control"] = control or {
        "available": False,
        "reason": "Fewer than 20 store-days — a shuffle control is not computable.",
    }
    return _LIVE_CONTROL_CACHE["control"]

@app.get("/mining/anomalies")
def mining_anomalies(limit: int = 50, user=Depends(current_user)):
    mining_dir = get_active_mining_dir()
    anom_file = mining_dir / "anomalies.csv"
    if anom_file.exists():
        import pandas as pd
        df = pd.read_csv(anom_file)
        return df.head(limit).to_dict(orient="records")
    return []

@app.get("/evaluation/scorecard")
def evaluation_scorecard(user=Depends(current_user)):
    mining_dir = get_active_mining_dir()
    backtest_file = mining_dir / "backtest_report.json"
    if backtest_file.exists():
        return json.loads(backtest_file.read_text())
    return {
        "dataset": "No evaluation report found",
        "methodology": "Rolling-origin backtesting across product clusters",
        # null, not 0.0 — a fabricated zero would render as a perfect score and
        # trip the "<10% industry target" success state in the UI.
        "overall_wape": None,
        "overall_mape": None,
        "prediction_interval_coverage_p10_p90": None,
        "simulated_revenue_lift_pct": None,
        "simulated_margin_lift_pct": None
    }

# --- EXECUTIVE KPIS ---
@app.get("/kpis")
def kpis(user=Depends(current_user)):
    pending = int(scalar(execute("SELECT COUNT(*) AS pending_count FROM price_recommendations WHERE status='pending'", (), True), "pending_count"))
    hist = int(scalar(execute("SELECT COUNT(*) AS sales_count FROM fact_sales", (), True), "sales_count"))
    # Reconciled 7-day catalog forecast totals
    import pandas as pd
    import json as _json
    mining_dir = get_active_mining_dir()
    elast_file = mining_dir / "elasticity.json"

    max_d_row = execute("SELECT MAX(sale_date) as md FROM fact_sales", (), True)
    total_rev = 0.0
    total_margin = 0.0
    total_units = 0.0
    if max_d_row and max_d_row[0]["md"]:
        max_d = pd.to_datetime(max_d_row[0]["md"])
        start_7d = (max_d - pd.Timedelta(days=6)).strftime("%Y-%m-%d")
        cat_rows = execute(
            placeholder("""
                SELECT
                    COALESCE(SUM(recent.units_7d * latest.price), 0) AS total_revenue,
                    COALESCE(SUM(recent.units_7d * (latest.price - p.base_cost)), 0) AS total_margin,
                    COALESCE(SUM(recent.units_7d), 0) AS total_units
                FROM (
                    SELECT sku, store_id, SUM(units_sold) AS units_7d
                    FROM fact_sales
                    WHERE sale_date >= ?
                    GROUP BY sku, store_id
                ) recent
                JOIN (
                    SELECT fs.sku, fs.store_id, fs.price
                    FROM fact_sales fs
                    JOIN (
                        SELECT sku, store_id, MAX(sale_date) as max_date
                        FROM fact_sales GROUP BY sku, store_id
                    ) m ON fs.sku = m.sku AND fs.store_id = m.store_id AND fs.sale_date = m.max_date
                ) latest ON recent.sku = latest.sku AND recent.store_id = latest.store_id
                JOIN dim_product p ON p.sku = recent.sku
            """),
            (start_7d,),
            True
        )
        if cat_rows:
            total_rev = float(cat_rows[0]["total_revenue"] or 0)
            total_margin = float(cat_rows[0]["total_margin"] or 0)
            total_units = float(cat_rows[0]["total_units"] or 0)

    # Top Opportunities (Item 8):
    # Lift = expected revenue/margin vs current price (q1 = q0 * (p1/p0)^beta)
    # Exclude hold items; never show negative lift as an opportunity; show price change and lift separately
    recs_candidates = execute(
        """SELECT r.sku, r.store_id, r.current_price, r.recommended_price, r.override_price,
                  r.expected_demand, r.expected_revenue, r.expected_margin, r.objective,
                  p.name product_name, p.category, p.base_cost
           FROM price_recommendations r JOIN dim_product p ON p.sku = r.sku
           WHERE r.status IN ('pending', 'approved')""",
        (),
        True
    )

    skus_elast = {}
    if elast_file.exists():
        try:
            skus_elast = _json.loads(elast_file.read_text()).get("skus", {})
        except Exception:
            pass

    opportunities = []
    for raw in recs_candidates:
        r = dict(raw)
        p0 = float(r["current_price"])
        # Mirror GET /recommendations exactly: an approved manager override
        # changes the price the lift must be computed at.
        p1 = float(r.get("override_price") or r["recommended_price"])
        q1 = float(r["expected_demand"])
        cost = float(r.get("base_cost") or (p0 * 0.6))
        obj = r.get("objective", "revenue")

        if p0 <= 0 or p1 <= 0:
            continue

        price_change_pct = ((p1 - p0) / p0) * 100

        # Exclude "hold" items (no change / negligible change)
        if abs(price_change_pct) < 0.2:
            continue

        beta = float(skus_elast.get(r["sku"], {}).get("beta_shrunk", skus_elast.get(r["sku"], {}).get("beta", -1.0)))

        metrics = _lift_metrics(p0, p1, q1, beta, cost, obj)

        # Never show negative lift as an opportunity
        if metrics["lift_pct"] <= 0.0:
            continue

        opportunities.append({
            "sku": r["sku"],
            "store_id": r["store_id"],
            "current_price": round(p0, 2),
            "recommended_price": round(p1, 2),
            "price_change_pct": metrics["price_change_pct"],
            "lift_pct": metrics["lift_pct"],
            "revenue_lift_pct": metrics["revenue_lift_pct"],
            "margin_lift_pct": metrics["margin_lift_pct"],
            "objective": obj,
            "product_name": r["product_name"],
            "category": r["category"]
        })

    opportunities.sort(key=lambda x: x["lift_pct"], reverse=True)
    top = opportunities[:6]

    cluster_counts = execute(
        "SELECT cluster, COUNT(*) as count FROM dim_product GROUP BY cluster ORDER BY cluster",
        (),
        True
    )

    # Load backtest report for real metrics
    backtest_file = mining_dir / "backtest_report.json"
    backtest = _json.loads(backtest_file.read_text()) if backtest_file.exists() else {}
    # overall_wape is null (not 0.0) when history is too short to evaluate —
    # guard so float(None) cannot raise.
    real_wape = float(backtest["overall_wape"]) if backtest.get("overall_wape") is not None else None
    real_mape = float(backtest["overall_mape"]) if backtest.get("overall_mape") is not None else None
    # A dataset too short to backtest has no fold trend either: null, not a
    # flat [wape]*5 or [0.0]*5 line drawn as if accuracy were measured.
    mape_series = backtest.get("mape_trend") if real_wape is not None else None

    # None when the metric was never computed or is unparseable — the UI
    # renders "n/a" instead of a fabricated 0.0% lift.
    def _parse_lift(raw) -> float | None:
        if raw is None:
            return None
        try:
            return float(str(raw).replace("+", "").replace("%", "").strip())
        except Exception:
            return None

    rev_lift = _parse_lift(backtest.get("simulated_revenue_lift_pct"))
    mg_lift = _parse_lift(backtest.get("simulated_margin_lift_pct"))

    active_ds = get_active_dataset()

    return {
        "forecast_horizon": "Next 7 Days",
        "forecasted_revenue": round(total_rev, 2),
        "forecasted_margin": round(total_margin, 2),
        "forecasted_units": round(total_units, 0),
        "simulated_lift_pct": rev_lift,
        "simulated_margin_lift_pct": mg_lift,
        "pending_price_changes": pending,
        "sales_rows": hist,
        "sku_count": active_ds["sku_count"],
        "store_count": active_ds["store_count"],
        "active_dataset": active_ds["name"],
        "active_source": active_ds["active_dataset"],
        "overall_wape": real_wape,
        "overall_mape": real_mape,
        "mape_trend": mape_series,
        "top_lifts": top,
        "cluster_distribution": [dict(x) for x in cluster_counts]
    }

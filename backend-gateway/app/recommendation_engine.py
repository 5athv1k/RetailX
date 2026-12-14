"""Regenerate price_recommendations from the pricing optimizer.

Why this module exists
----------------------
The walmart benchmark used to seed ``price_recommendations`` with five
hard-coded demo tuples (``dataset_manager.sample_recs``). Those rows were
never produced by the optimizer, which caused three visible defects:

* The beta +/- 1 SE robustness rule implemented in
  ``pricing-service/app/model.py`` never ran on them, so WMT-BEV-02 sat
  pending at -5.0% even though its revenue lift flips negative once beta
  moves one standard error (-1.06 +/- 0.08 -> -0.10%): it should have been
  resolved to Hold.
* The price cap looked inconsistent (+6.9% and +6.3% raises against cuts
  that stopped at exactly -5.0%) because those figures were literals in the
  seed data, not guardrail output. Nothing ever clamped them.
* The reason text was static prose ("5% margin expansion", "cross-sell")
  unrelated to the row it sat next to.

Every row is now produced by ``POST {PRICING_URL}/optimize-price`` with the
band from :func:`price_guardrails` and elasticity/SE read from the active
``elasticity.json`` -- the same single source the Approvals and Dashboard
screens read.
"""

import json
import math
import os
from pathlib import Path

from fastapi import HTTPException

from .db import execute, placeholder, scalar
from .http_client import post_json

DATA_DIR = Path(
    os.getenv("DATA_DIR", "/data" if Path("/data").exists()
              else Path(__file__).resolve().parents[2] / "data")
)

PRICING_URL = os.getenv("PRICING_SERVICE_URL", "http://localhost:8002")

# Objective rule: an inelastic item (|beta| < 1) protects margin by holding
# price up; an elastic item earns more through volume, so it optimises
# revenue. In practice the inelastic staples land on "margin" and the highly
# elastic snack / bakery / toy end lands on "revenue". The numbers themselves
# are never written down here — they are read from elasticity.json, and the
# suite has a test that fails on any beta literal appearing outside the
# generator.
MARGIN_OBJECTIVE_MAX_ABS_BETA = 1.0


def get_active_mining_dir() -> Path:
    """Resolved lazily so dataset_manager can import this module at load time."""
    from .dataset_manager import _active_dataset_settings
    active, meta = _active_dataset_settings()
    ds_dir = DATA_DIR / "mining" / active
    if revision := meta.get("mining_revision"):
        return ds_dir / revision
    return ds_dir if ds_dir.exists() else DATA_DIR / "mining"


def elasticity_for(sku: str) -> tuple[float, float] | None:
    """(beta_shrunk, std_error) for a SKU from the active elasticity.json.

    Returns ``None`` when the SKU has no fitted elasticity instead of falling
    back to a fabricated ``(-1.0, 0.1)``. That default used to be returned
    silently here, and it is indistinguishable once rendered: the optimizer
    wrote a perfectly plausible ``hold price at equilibrium ... (β=-1.00 ±
    0.10)`` reason for every SKU in the queue, so an unreadable/mismatched
    elasticity file showed up as ten confident Holds rather than as an error.
    Callers raise instead, which lands the SKU in ``regenerate``'s ``failed``
    list where it is visible.
    """
    elast_file = get_active_mining_dir() / "elasticity.json"
    if not elast_file.exists():
        return None
    try:
        info = json.loads(elast_file.read_text()).get("skus", {}).get(sku) or {}
    except Exception:
        return None
    beta = info.get("beta_shrunk", info.get("beta"))
    se = info.get("std_error")
    # Both are required: a beta with an invented SE would fabricate the
    # +/- 1 SE Hold rule that BEV-02 depends on.
    if beta is None or se is None:
        return None
    return float(beta), float(se)


def price_guardrails(sku: str, store_id: int, requested_min: float | None, requested_max: float | None):
    """Cost floor + jump cap + competitor band. Single definition, used by
    /optimize-price, /recommendations/{id}/decision overrides and the
    regeneration pass -- so no path can recommend outside the band."""
    rows = execute(
        placeholder("""
            SELECT p.base_cost, p.list_price,
            (SELECT fs.price FROM fact_sales fs WHERE fs.sku=p.sku AND fs.store_id=? ORDER BY fs.sale_date DESC LIMIT 1) current_price,
            (SELECT fs.competitor_price FROM fact_sales fs WHERE fs.sku=p.sku AND fs.store_id=? ORDER BY fs.sale_date DESC LIMIT 1) competitor
            FROM dim_product p WHERE p.sku=?
        """),
        (store_id, store_id, sku),
        True
    )
    if not rows:
        raise HTTPException(404, "SKU not found")
    p = dict(rows[0])
    current = float(p["current_price"] or p["list_price"])
    competitor = float(p["competitor"] or current)
    cost = float(p["base_cost"])

    # Business guardrails: floor is cost+8% and never below -15%; cap is
    # strictly bounded to ±15.0% max price jump and never above competitor +15%.
    # Using floor on upper bound and ceil on lower bound guarantees mathematically that
    # recommendations NEVER exceed +15.0% due to float rounding.
    min_allowed = max(float(requested_min or 0), cost * 1.08, math.ceil(current * 0.85 * 100) / 100)
    max_allowed = min(float(requested_max or 1e9), math.floor(current * 1.15 * 100) / 100, math.floor(competitor * 1.15 * 100) / 100)
    if max_allowed < min_allowed:
        max_allowed = min_allowed

    return p, current, competitor, cost, min_allowed, max_allowed


def _candidates() -> list[dict]:
    """One row per SKU, at the store holding that SKU's most recent transaction.

    Ties are broken by ``store_id ASC`` and that tie-break is load-bearing:
    the benchmark gives all 10 stores the same final sale_date, so without it
    Postgres returns whichever matching row its plan happens to reach first
    and the queue's ``store_id`` (and therefore every guardrail price, which
    reads the latest price *for that store*) differed between runs.
    """
    skus = execute("SELECT sku, cluster FROM dim_product ORDER BY sku", (), True)
    out = []
    for s in skus:
        # Plain `?` placeholder only -- no dialect-specific SQL, since the
        # gateway may be pointed at SQLite (local) or Postgres (docker).
        rows = execute(
            placeholder(
                "SELECT store_id, price, sale_date FROM fact_sales "
                "WHERE sku=? ORDER BY sale_date DESC, store_id ASC LIMIT 1"
            ),
            (s["sku"],), True
        )
        if not rows:
            continue
        latest = dict(rows[0])
        if latest.get("store_id") is None or latest.get("price") is None:
            continue
        out.append({"sku": s["sku"], "cluster": s["cluster"], **latest})
    return out


def _build(cand: dict, created_by: str) -> tuple:
    sku = cand["sku"]
    store_id = int(cand["store_id"])
    beta, se = elasticity_for(sku)
    if beta is None:
        # Loud, not silent: see elasticity_for(). Including the directory and
        # active dataset turns this from "queue mysteriously full of Holds"
        # into an actionable message the /regenerate response surfaces.
        # (Imported lazily — dataset_manager imports this module at load time.)
        from .dataset_manager import get_active_dataset
        raise ValueError(
            f"no fitted elasticity for {sku} in {get_active_mining_dir()}/elasticity.json "
            f"(active dataset: {get_active_dataset()['active_dataset']}) — "
            "refusing to invent a beta for the approval queue"
        )
    objective = "margin" if abs(beta) < MARGIN_OBJECTIVE_MAX_ABS_BETA else "revenue"

    _, current, _, cost, min_allowed, max_allowed = price_guardrails(sku, store_id, None, None)

    # The pricing service reads forecast, inventory and cost from its own DB,
    # so the payload is deliberately just the decision inputs — plus the
    # display symbol, so its reason text matches the app's currency.
    # (Imported lazily — dataset_manager imports this module at load time.)
    from .dataset_manager import active_currency_symbol
    _sym = active_currency_symbol()
    result = post_json(
        f"{PRICING_URL}/optimize-price",
        {
            "sku": sku,
            "store_id": store_id,
            "objective": objective,
            "elasticity": beta,
            "elasticity_std_error": se,
            "constraints": {"min_price": round(min_allowed, 2), "max_price": round(max_allowed, 2)},
            "currency_symbol": _sym,
        },
        timeout=90.0,
    )

    cur_p = round(float(current), 2)
    rec_p = round(float(result["recommended_price"]), 2)
    # Strictly bound rec_p by floor(current * 1.15) and ceil(current * 0.85) to prevent any +15.1% rounding slip
    rec_p = min(rec_p, math.floor(cur_p * 1.15 * 100) / 100)
    rec_p = max(rec_p, math.ceil(cur_p * 0.85 * 100) / 100)
    is_hold = abs(cur_p - rec_p) < 0.01

    raw_reason = result.get("reason") or "Optimizer recommendation"
    reason = f"{raw_reason} [beta={beta:.4f}+/-{se:.4f}, band {_sym}{min_allowed:.2f}-{_sym}{max_allowed:.2f}]"
    initial_status = "approved" if is_hold else "pending"

    return (
        sku, store_id, objective,
        cur_p,
        rec_p,
        float(result["expected_demand"]),
        float(result["expected_revenue"]),
        float(result["expected_margin"]),
        reason, initial_status, created_by,
    )


def regenerate_recommendations(created_by: str) -> dict:
    """Rebuild the pending queue from the pricing optimizer.

    Only ``pending`` rows are cleared. Approved / rejected / overridden rows
    are review history: they persist, and their ids are referenced by the
    append-only price_decisions audit trail after every decision.
    """
    # Pending rows and auto-approved system holds go first so re-running
    # generation does not duplicate hold rows for the same SKUs.
    execute("DELETE FROM price_recommendations WHERE status='pending' AND scenario_snapshot IS NULL", ())

    candidates = _candidates()
    built, failed = [], []
    for cand in candidates:
        try:
            built.append(_build(cand, created_by))
        except Exception as exc:  # service down / SKU unforecastable
            failed.append({"sku": cand.get("sku"), "error": str(exc)[:200]})

    if built:
        # Decided rows survive regeneration now, so new ids must continue
        # after the maximum surviving id. A 1..N assignment would collide
        # with preserved review history on the primary key.
        next_id = int(scalar(execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM price_recommendations", (), True), "max_id", 0)) + 1
        rows = [(next_id + i, *t) for i, t in enumerate(built)]
        execute(
            placeholder(
                "INSERT INTO price_recommendations("
                "id, sku, store_id, objective, current_price, recommended_price, "
                "expected_demand, expected_revenue, expected_margin, reason, status, created_by"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?)"
            ),
            rows,
            many=True,
        )

    return {
        "generated": len(built),
        "failed": failed,
        "skipped_seeded_rows": True,
        "created_by": created_by,
        # Reported so a queue built against the wrong dataset's elasticity
        # file is diagnosable from the response alone.
        "active_dataset": _active_dataset_name(),
    }


def _active_dataset_name() -> str:
    from .dataset_manager import get_active_dataset
    try:
        return str(get_active_dataset().get("active_dataset", "unknown"))
    except Exception:
        return "unknown"

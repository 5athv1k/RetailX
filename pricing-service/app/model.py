import math
import numpy as np

def elasticity(rows):
    if len(rows) < 12:
        return -1.0
    prices = np.array([max(float(r["price"]), 0.01) for r in rows])
    qty = np.array([max(float(r["units_sold"]), 0.1) for r in rows])
    promo = np.array([float(r.get("promo", 0) if hasattr(r, "get") else r["promo"]) for r in rows])
    comp = np.array([max(float(r.get("competitor_price", p) if hasattr(r, "get") else (r["competitor_price"] if "competitor_price" in r else p)), 0.01) for r, p in zip(rows, prices)])
    x = np.column_stack([np.ones(len(rows)), np.log(prices), promo, np.log(comp)])
    y = np.log(qty)
    try:
        coef = np.linalg.lstsq(x, y, rcond=None)[0]
        # Elasticity coefficient is coef[1]
        b = float(coef[1])
        return float(np.clip(b, -2.8, -0.20))
    except Exception:
        return -1.0

def simulate(current_price, cost, forecast, elasticity_value, price):
    base = max(forecast, 0.1)
    # Counterfactual iso-elastic demand curve
    price_ratio = max(price, 0.01) / max(current_price, 0.01)
    demand = max(base * (price_ratio ** elasticity_value), 0.1)
    revenue = price * demand
    margin = (price - cost) * demand
    return demand, revenue, margin

def generate_sensitivity_curve(current_price, cost, forecast, elasticity_value, min_price, max_price, steps=25):
    """Generate curve for interactive price simulator showing concave revenue & margin curves."""
    prices = np.linspace(min_price, max_price, steps)
    curve = []
    for p in prices:
        d, rev, mg = simulate(current_price, cost, forecast, elasticity_value, float(p))
        curve.append({
            "price": round(float(p), 2),
            "demand": round(float(d), 1),
            "revenue": round(float(rev), 2),
            "margin": round(float(mg), 2)
        })
    return curve

def apply_price_ending_within_band(price: float, min_price: float, max_price: float, endings=(0.99, 0.49, 0.95)) -> float:
    """Apply psychological price endings (.99, .49, .95) while strictly enforcing [min_price, max_price].

    Chooses the nearest valid ending INSIDE the band. Never rounds outward past the cap.
    """
    if price < 2.0 or max_price < min_price:
        return round(max(min_price, min(max_price, price)), 2)

    int_part = int(price)
    candidates = []
    for base in [int_part - 1, int_part, int_part + 1]:
        for end in endings:
            cand = round(base + end, 2)
            if min_price <= cand <= max_price:
                candidates.append(cand)

    if not candidates:
        # If no standard ending fits inside the band, clamp strictly inside the band
        return round(max(min_price, min(max_price, price)), 2)

    # Pick the candidate ending inside the band closest to the target price
    best_cand = min(candidates, key=lambda c: (abs(c - price), -c))
    return best_cand

def optimize(
    current_price: float,
    cost: float,
    forecast: float,
    elasticity_value: float,
    objective: str,
    min_price: float,
    max_price: float,
    inventory: float,
    elasticity_se: float = 0.1,
    competitor_price: float | None = None,
    currency_symbol: str = "₹"
):
    # Enforce strict floor/ceil mathematically to guarantee recommendations NEVER exceed +/-15.0%
    hard_max_15 = math.floor(current_price * 1.15 * 100) / 100
    hard_min_15 = math.ceil(current_price * 0.85 * 100) / 100
    max_price = round(min(max_price, hard_max_15), 2)
    min_price = round(max(min_price, hard_min_15), 2)
    if max_price < min_price:
        max_price = min_price

    # ── ACTION GATE: ECONOMIC IDENTIFICATION & NOISE FILTER ────────────────
    # Standard economic theory requires downward-sloping demand (beta < 0).
    # If beta >= -0.05 (positive/zero slope, reverse causality), or if the
    # 95% confidence interval includes zero (beta + 1.96*se >= 0), or if
    # standard error indicates pure noise (se > 1.50 or beta < -3.5),
    # the Action Gate triggers: NO PRICE CHANGE CAN BE SAFELY RECOMMENDED.
    # The system holds the price at current_price with 0.0% lift.
    is_action_gated = False
    action_gate_reason = ""
    if elasticity_value >= -0.05:
        is_action_gated = True
        action_gate_reason = (
            f"hold price at {currency_symbol}{current_price:.2f}: non-conforming demand elasticity "
            f"(β={elasticity_value:.2f} ± {elasticity_se:.2f} ≥ 0). Downward-sloping demand (β < 0) "
            "required to safely adjust pricing."
        )
    elif (elasticity_value + 1.96 * elasticity_se) >= 0.0:
        is_action_gated = True
        ci_high = elasticity_value + 1.96 * elasticity_se
        ci_low = elasticity_value - 1.96 * elasticity_se
        action_gate_reason = (
            f"hold price at {currency_symbol}{current_price:.2f}: demand elasticity 95% CI "
            f"[{ci_low:.2f}, {ci_high:.2f}] includes zero (β={elasticity_value:.2f} ± {elasticity_se:.2f}). "
            "Insufficient statistical confidence to alter price."
        )
    elif elasticity_value < -3.5:
        is_action_gated = True
        action_gate_reason = (
            f"hold price at {currency_symbol}{current_price:.2f}: elasticity estimate is excessively "
            f"extreme (β={elasticity_value:.2f} ± {elasticity_se:.2f} < -3.5) indicating sample noise "
            "rather than true consumer sensitivity."
        )
    elif elasticity_se > 1.50:
        is_action_gated = True
        action_gate_reason = (
            f"hold price at {currency_symbol}{current_price:.2f}: high parameter uncertainty "
            f"(SE={elasticity_se:.2f} > 1.50). Elasticity estimate not statistically identified."
        )

    if is_action_gated:
        curr_d, curr_rev, curr_mg = simulate(current_price, cost, forecast, min(elasticity_value, -0.10), current_price)
        curr_capped_d = min(curr_d, max(inventory, 1.0))
        return (
            float(current_price),
            float(curr_capped_d),
            float(current_price * curr_capped_d),
            float((current_price - cost) * curr_capped_d),
            action_gate_reason,
            0.0,
            0.0
        )

    # 1. Grid search over allowed prices including explicitly the current price (hold option)
    raw_grid = np.linspace(min_price, max_price, 51)
    grid_prices = sorted(list(set([round(float(p), 2) for p in raw_grid] + [round(float(current_price), 2)])))
    grid_prices = [p for p in grid_prices if min_price <= p <= max_price]

    values = []
    scores = []

    for price in grid_prices:
        demand, revenue, margin = simulate(current_price, cost, forecast, elasticity_value, price)
        capped_demand = min(demand, max(inventory, 1.0))
        effective_rev = price * capped_demand
        effective_margin = (price - cost) * capped_demand

        values.append((price, capped_demand, effective_rev, effective_margin, demand))
        if objective == "revenue":
            scores.append(effective_rev)
        elif objective == "margin":
            scores.append(effective_margin)
        elif objective == "clearance":
            penalty = -10000 if price < cost else 0
            scores.append(capped_demand * 10 + effective_margin * 0.2 + penalty)
        else:
            scores.append(effective_rev)

    best_idx = int(np.argmax(scores))
    rp, rd, rr, rm, uncapped_demand = values[best_idx]

    # Apply price endings rule: .99/.49/.95 chosen strictly INSIDE the band [min_price, max_price]
    if rp >= 3.0:
        rp_ended = apply_price_ending_within_band(rp, min_price, max_price)
        # Recalculate performance at the ended price
        d_ended, rev_ended, mg_ended = simulate(current_price, cost, forecast, elasticity_value, rp_ended)
        capped_d_ended = min(d_ended, max(inventory, 1.0))
        rp = rp_ended
        rd = capped_d_ended
        rr = rp * capped_d_ended
        rm = (rp - cost) * capped_d_ended

    # 2. Baseline current performance for counterfactual comparison
    curr_d, curr_rev, curr_mg = simulate(current_price, cost, forecast, elasticity_value, current_price)
    curr_capped_d = min(curr_d, max(inventory, 1.0))
    curr_effective_rev = current_price * curr_capped_d
    curr_effective_mg = (current_price - cost) * curr_capped_d

    rev_lift_pct = round(((rr - curr_effective_rev) / max(curr_effective_rev, 1e-6)) * 100, 2)
    mg_lift_pct = round(((rm - curr_effective_mg) / max(abs(curr_effective_mg), 1e-6)) * 100, 2)
    primary_lift = mg_lift_pct if objective == "margin" else rev_lift_pct

    # 3. Robustness Rule: only recommend a price change if expected lift > 0 at beta +/- 1 SE
    diff = rp - current_price
    is_robust = True
    if abs(diff) >= 0.05:
        b_low = elasticity_value - elasticity_se
        b_high = elasticity_value + elasticity_se

        d_low, rev_low, mg_low = simulate(current_price, cost, forecast, b_low, rp)
        d_high, rev_high, mg_high = simulate(current_price, cost, forecast, b_high, rp)

        if objective == "margin":
            lift_low = ((mg_low - curr_effective_mg) / max(abs(curr_effective_mg), 1e-6)) * 100
            lift_high = ((mg_high - curr_effective_mg) / max(abs(curr_effective_mg), 1e-6)) * 100
        else:
            lift_low = ((rev_low - curr_effective_rev) / max(curr_effective_rev, 1e-6)) * 100
            lift_high = ((rev_high - curr_effective_rev) / max(curr_effective_rev, 1e-6)) * 100

        if min(lift_low, lift_high) <= 0:
            is_robust = False
            rp = current_price
            rd = curr_capped_d
            rr = curr_effective_rev
            rm = curr_effective_mg
            rev_lift_pct = 0.0
            mg_lift_pct = 0.0
            diff = 0.0

    # 4. Generate reason text based on actual binding constraint
    elasticity_type = "Inelastic" if abs(elasticity_value) < 1.0 else "Elastic"
    if not is_robust:
        reason = f"hold price at equilibrium {currency_symbol}{current_price:.2f}: price change does not provide robust positive lift across parameter uncertainty (β={elasticity_value:.2f} ± {elasticity_se:.2f})"
    elif abs(diff) < 0.05:
        reason = f"hold price at equilibrium {currency_symbol}{current_price:.2f}: current price maximizes expected {objective}"
    elif abs(rp - min_price) < 0.02:
        reason = f"bound-limited by price floor ({currency_symbol}{min_price:.2f}): 8% cost markup active, lower price would erode margin"
    elif abs(rp - max_price) < 0.02:
        reason = f"bound-limited by price cap ({currency_symbol}{max_price:.2f}): upper guardrail band active, higher price constrained"
    elif uncapped_demand > inventory and inventory > 0:
        reason = f"inventory-limited: demand ({uncapped_demand:.0f} units) constrained by available stock ({inventory:.0f} units)"
    elif diff > 0:
        pct_change = (diff / current_price) * 100
        reason = f"raise price by +{currency_symbol}{diff:.2f} (+{pct_change:.1f}%): {elasticity_type} demand (β={elasticity_value:.2f} ± {elasticity_se:.2f}), expected {objective} lift +{primary_lift:.1f}%"
    else:
        pct_change = (diff / current_price) * 100
        reason = f"lower price by -{currency_symbol}{abs(diff):.2f} ({pct_change:.1f}%): {elasticity_type} demand (β={elasticity_value:.2f} ± {elasticity_se:.2f}), expected {objective} lift +{primary_lift:.1f}%"

    return float(rp), float(rd), float(rr), float(rm), reason, rev_lift_pct, mg_lift_pct

#!/usr/bin/env python3
"""M5 FOODS_3 (subset) -> Upload Studio contract CSV.

Standalone data prep only: reads the three M5 forecasting files, emits
``data/m5/m5_foods3_daily.csv`` with exactly the columns the Upload Studio
requires (sale_date, sku, store_id, units_sold, price, promo, holiday).

No imports from the app, no database access, no pipeline changes.

Mapping notes
-------------
* ``store_id``: the Upload Studio coerces store_id with
  ``pd.to_numeric(...).fillna(1)``, so raw M5 codes like "CA_1" would
  silently collapse every store into store 1. We map them to fixed ints.
* ``promo``: M5 SNAP flag for the store's state OR any calendar event day.
* ``holiday``: any calendar event day (event_name_1 or event_name_2).
* Rows before an item's first priced week are dropped (pre-introduction;
  sales there are zero by definition). ``cost`` is not emitted, so the
  upload defaults it to 60% of price and says so with a warning.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
# Tried in order; the third entry has a literal trailing space in the real
# folder name on disk (downloaded that way — see repo notes).
INPUT_CANDIDATES = ("data/m5", "data/data_m5", "data/data_m5 ", "data_m5")
FILES = ("sales_train_validation.csv", "sell_prices.csv", "calendar.csv")
DEFAULT_OUT = ROOT / "data" / "m5" / "m5_foods3_daily.csv"
# Mirrors MAX_UPLOAD_BYTES in backend-gateway/app/main.py — the file we
# produce is meant to be uploaded through that endpoint.
UPLOAD_LIMIT_BYTES = 50 * 1024 * 1024
DEPT = "FOODS_3"

# Fixed mapping so store_id stays numeric end to end (see module docstring).
STORE_MAP = {
    "CA_1": 1, "CA_2": 2, "CA_3": 3, "CA_4": 4,
    "TX_1": 5, "TX_2": 6, "TX_3": 7,
    "WI_1": 8, "WI_2": 9, "WI_3": 10,
}


def resolve_input_dir(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit)
        missing = [f for f in FILES if not (p / f).exists()]
        if missing:
            raise SystemExit(f"--input-dir {p} is missing: {', '.join(missing)}")
        return p
    for cand in INPUT_CANDIDATES:
        p = ROOT / cand
        if all((p / f).exists() for f in FILES):
            return p
    raise SystemExit(
        "Could not find the M5 files. Tried:\n  "
        + "\n  ".join(str(ROOT / c) for c in INPUT_CANDIDATES)
        + "\nUse --input-dir PATH to point at the folder holding "
        + ", ".join(FILES)
    )


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--items", type=int, default=200,
                    help="Use the first N FOODS_3 items (default: 200).")
    ap.add_argument("--full", action="store_true",
                    help="Use all %s items (overrides --items)." % DEPT)
    ap.add_argument("--since", metavar="YYYY-MM-DD",
                    help="Only emit sales on/after this date (trims rows).")
    ap.add_argument("--until", metavar="YYYY-MM-DD",
                    help="Only emit sales on/before this date.")
    ap.add_argument("--input-dir", metavar="PATH",
                    help="Folder holding the three M5 CSVs (auto-detected "
                         "if omitted).")
    ap.add_argument("--out", metavar="PATH", default=str(DEFAULT_OUT),
                    help=f"Output CSV (default: {DEFAULT_OUT}).")
    return ap.parse_args()


def main() -> None:
    args = parse_args()
    t0 = time.perf_counter()

    in_dir = resolve_input_dir(args.input_dir)
    print(f"input dir : {in_dir}")
    print(f"mode      : {'FULL 823 items' if args.full else f'first {args.items} items'}"
          + (f" | dates {args.since or '*'} .. {args.until or '*'}"))

    # ── calendar: dates, week keys, SNAP flags, event days ──────────────────
    cal = pd.read_csv(in_dir / "calendar.csv", parse_dates=["date"])
    cal["is_event"] = (
        cal["event_name_1"].notna() | cal["event_name_2"].notna()
    ).astype("int8")
    cal_keep = cal[["d", "date", "wm_yr_wk", "is_event",
                    "snap_CA", "snap_TX", "snap_WI"]].copy()

    if args.since or args.until:
        mask = pd.Series(True, index=cal_keep.index)
        if args.since:
            mask &= cal_keep["date"] >= pd.Timestamp(args.since)
        if args.until:
            mask &= cal_keep["date"] <= pd.Timestamp(args.until)
        allowed_d = set(cal_keep.loc[mask, "d"])
        cal_keep = cal_keep.loc[mask]
    else:
        allowed_d = set(cal_keep["d"])

    # ── sales: filter department/items in the wide format, then melt ────────
    sales_path = in_dir / "sales_train_validation.csv"
    header = pd.read_csv(sales_path, nrows=0).columns
    d_cols = [c for c in header if c.startswith("d_")]
    # int32 (not int16) so an extreme holiday spike can never overflow.
    dtype = {c: "int32" for c in d_cols}
    sales = pd.read_csv(sales_path, dtype=dtype)

    sales = sales[sales["dept_id"] == DEPT]
    if sales.empty:
        raise SystemExit(f"No rows with dept_id={DEPT} in {sales_path}")
    items = pd.unique(sales["item_id"])          # first-appearance order
    if not args.full:
        items = items[: max(args.items, 1)]
        sales = sales[sales["item_id"].isin(items)]
    item_set = set(items)
    print(f"source    : {len(sales):,} series | {len(item_set):,} items | "
          f"{len(d_cols):,} day columns")

    value_vars = [c for c in d_cols if c in allowed_d]
    if len(value_vars) < 200:
        raise SystemExit(
            f"Date filter leaves only {len(value_vars)} days; the backtest "
            "needs at least 200 unique dates. Widen --since/--until."
        )

    long = pd.melt(
        sales,
        id_vars=["store_id", "item_id", "state_id"],
        value_vars=value_vars,
        var_name="d",
        value_name="units_sold",
    )
    del sales
    print(f"melted    : {len(long):,} rows x {len(value_vars)} days")

    # ── real dates, week keys, SNAP + event flags ───────────────────────────
    long = long.merge(cal_keep, on="d", how="left")

    # ── sell_prices: weekly per (store, item, week), joined then ffilled ────
    chunks = []
    for chunk in pd.read_csv(in_dir / "sell_prices.csv", chunksize=500_000):
        chunks.append(chunk[chunk["item_id"].isin(item_set)])
    prices = pd.concat(chunks, ignore_index=True)
    del chunks
    prices["sell_price"] = prices["sell_price"].astype("float32")
    n_price_rows = len(prices)
    long = long.merge(prices, on=["store_id", "item_id", "wm_yr_wk"], how="left")
    long.rename(columns={"sell_price": "price"}, inplace=True)
    del prices

    # Sort once, then forward-fill interior price gaps per series. Rows still
    # NaN afterwards are pre-introduction days (no price ever existed).
    long = long.sort_values(["store_id", "item_id", "date"],
                            kind="mergesort").reset_index(drop=True)
    joined_nan = long["price"].isna()
    long["price"] = long.groupby(["store_id", "item_id"], sort=False)["price"].ffill()
    bridged = int((joined_nan & long["price"].notna()).sum())
    dropped = int(long["price"].isna().sum())
    long = long.dropna(subset=["price"])
    long["store_num"] = long["store_id"].map(STORE_MAP).astype("int8")
    if long["store_num"].isna().any():
        unknown = sorted(long.loc[long["store_num"].isna(), "store_id"].unique())
        raise SystemExit(f"Unmapped M5 store codes: {unknown}")
    print(f"price join: {n_price_rows:,} weekly price rows | "
          f"{bridged:,} gap-days ffilled | {dropped:,} pre-introduction rows dropped")

    # ── promo = state SNAP OR event day; holiday = event day ────────────────
    state = long["state_id"].to_numpy()
    snap = np.select(
        [state == "CA", state == "TX"],
        [long["snap_CA"].to_numpy(), long["snap_TX"].to_numpy()],
        default=long["snap_WI"].to_numpy(),
    )
    event = long["is_event"].to_numpy()
    promo = ((snap == 1) | (event == 1)).astype("int8")
    holiday = event.astype("int8")

    # ── Upload Studio contract columns, exactly ─────────────────────────────
    out = pd.DataFrame({
        "sale_date": long["date"],                       # datetime64
        "sku": long["item_id"],
        "store_id": long["store_num"],
        "units_sold": long["units_sold"].astype("int32"),
        "price": long["price"].astype("float64").round(2),
        "promo": promo,
        "holiday": holiday,
    }).sort_values(["store_id", "sku", "sale_date"], kind="mergesort")
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(out_path, index=False, date_format="%Y-%m-%d")

    # ── required stats ──────────────────────────────────────────────────────
    size = out_path.stat().st_size
    var_by_sku = out.groupby("sku")["price"].var()
    elapsed = time.perf_counter() - t0

    print()
    print("=== output ===")
    print(f"file            : {out_path}")
    print(f"rows            : {len(out):,}")
    print(f"unique SKUs     : {out['sku'].nunique():,}")
    print(f"unique stores   : {out['store_id'].nunique():,} "
          f"({', '.join(f'{k}->{v}' for k, v in STORE_MAP.items())})")
    print(f"date range      : {out['sale_date'].min().date()} .. "
          f"{out['sale_date'].max().date()} "
          f"({out['sale_date'].nunique()} unique dates)")
    print(f"file size       : {size / 1e6:.1f} MB "
          f"(Upload Studio limit {UPLOAD_LIMIT_BYTES / 1e6:.0f} MB) -> "
          + ("OK, will upload" if size <= UPLOAD_LIMIT_BYTES
             else "EXCEEDS LIMIT — rerun with fewer --items or a later --since"))
    print(f"runtime         : {elapsed:.1f}s" + (" (>300s target!)"
                                                if elapsed > 300 else ""))
    print()
    print("price variance per SKU:")
    for sku, v in var_by_sku.items():
        print(f"  {sku}: {v:.4f}")
    zero = int((var_by_sku.fillna(0) == 0).sum())
    print(f"summary         : min={var_by_sku.min():.4f} "
          f"median={var_by_sku.median():.4f} max={var_by_sku.max():.4f} | "
          f"{zero} SKU(s) with zero price variance (elasticity not estimable)")


if __name__ == "__main__":
    main()

import io
import json
import math
import os
from pathlib import Path
import random
import shutil
import threading
from datetime import datetime, timedelta
from functools import wraps
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.ensemble import IsolationForest
from statsmodels.tsa.seasonal import STL
from .db import connect, execute, placeholder, scalar
from .mining.run_mining import compute_log_log_panel_elasticity, json_safe, run_mining
from .recommendation_engine import regenerate_recommendations


class DatasetOperationBusy(Exception):
    """An upload or benchmark restore is already in progress."""


# Upload and benchmark restore both truncate and reload fact_sales, then
# retrain every model. When they overlap (a user clicks "Restore Synthetic
# Walmart Benchmark" while an upload's mining is still running), both
# operations "succeed" and the one that finishes LAST silently wins — in
# practice the upload re-activated company minutes after the switch, which
# looked exactly like "I cannot switch datasets". One operation at a time;
# the loser gets a 409 with a message the UI can show verbatim.
_DATASET_OP_LOCK = threading.Lock()


def _serialized_dataset_op(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not _DATASET_OP_LOCK.acquire(blocking=False):
            raise DatasetOperationBusy(
                "Another dataset operation (upload or benchmark restore) is "
                "already running. Wait for it to finish, then try again."
            )
        try:
            return fn(*args, **kwargs)
        finally:
            _DATASET_OP_LOCK.release()
    return wrapper

DATA_DIR = Path(os.getenv("DATA_DIR", "/data" if Path("/data").exists() else Path(__file__).resolve().parents[2] / "data"))
MINING_DIR = DATA_DIR / "mining"

CLUSTER_NAMES = {
    1: ("High-Volume Staples", "Everyday steady demand with low elasticity; inelastic staples and healthcare"),
    2: ("Premium & Discretionary", "Higher-priced goods with lower volume; electronics and automotive"),
    3: ("Promotional & Price-Elastic", "Highly responsive to discounts; apparel, snacks, baked goods, toys"),
    4: ("General Retail", "Catch-all for datasets with more than 3 natural clusters")
}

def get_active_dataset() -> dict:
    rows = execute("SELECT value FROM app_settings WHERE key='active_dataset'", (), True)
    active = rows[0]["value"] if rows else "walmart"
    meta_rows = execute("SELECT value FROM app_settings WHERE key='dataset_meta'", (), True)
    meta = json.loads(meta_rows[0]["value"]) if meta_rows else {}

    count_rows = execute("SELECT COUNT(*) AS total_sales FROM fact_sales", (), True)
    sales_count = int(scalar(count_rows, "total_sales", 0))

    sku_count_rows = execute("SELECT COUNT(DISTINCT sku) AS sku_count FROM fact_sales", (), True)
    sku_count = int(scalar(sku_count_rows, "sku_count", 0))

    store_count_rows = execute("SELECT COUNT(DISTINCT store_id) AS store_count FROM fact_sales", (), True)
    store_count = int(scalar(store_count_rows, "store_count", 0))

    return {
        "active_dataset": active,
        "name": "Synthetic Walmart-style benchmark" if active == "walmart" else ("Real M5 Walmart Dataset (Kaggle)" if active == "m5" else meta.get("name", "Uploaded Company Dataset")),
        "description": "Synthetic Walmart-style benchmark (100,100 generated rows, 10 SKUs, 10 stores)" if active == "walmart" else ("Real M5 Kaggle Dataset (842k daily sales across 10 Walmart stores with SNAP promos and events)" if active == "m5" else meta.get("description", "Custom Enterprise Retail Sales")),
        "currency": meta.get("currency", "USD" if active == "m5" else "INR"),
        "sales_count": sales_count,
        "sku_count": sku_count,
        "store_count": store_count,
        "last_updated": meta.get("updated_at", datetime.now().isoformat())
    }

SYMBOL_BY_CURRENCY = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "JPY": "¥"}

def active_currency_symbol() -> str:
    """Currency symbol for display, derived from the active dataset meta.

    Default INR: the app displays rupees (frontend lib/currency.ts mirrors
    this default). Every money string in the API goes through here so a
    currency change is one edit, not a source-wide hunt for glyphs.
    """
    return SYMBOL_BY_CURRENCY.get(get_active_dataset().get("currency", "INR"), "₹")

def set_active_dataset_meta(active: str, name: str, description: str, extra: dict = None):
    meta = {
        "name": name,
        "description": description,
        "updated_at": datetime.now().isoformat(),
        **(extra or {})
    }
    execute(
        placeholder("INSERT INTO app_settings(key, value, updated_at) VALUES('active_dataset', ?, CURRENT_TIMESTAMP) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP"),
        (active,)
    )
    execute(
        placeholder("INSERT INTO app_settings(key, value, updated_at) VALUES('dataset_meta', ?, CURRENT_TIMESTAMP) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP"),
        (json.dumps(meta),)
    )

def generate_sample_company_csv() -> str:
    """Generate a realistic retail company sales CSV template that users can download and test with."""
    categories = {
        "Beverages": [("BEV-101", "Cold Brew Coffee 250ml", 2.20, 4.49, -1.35), ("BEV-102", "Sparkling Citrus Drink 500ml", 1.40, 2.99, -1.45)],
        "Snacks": [("SNK-201", "Roasted Almonds & Sea Salt", 3.10, 5.99, -1.70), ("SNK-202", "Baked Multigrain Crackers", 1.80, 3.49, -1.60)],
        "Dairy & Fresh": [("DAI-301", "Organic Whole Milk 1L", 2.10, 3.29, -0.45), ("DAI-302", "Greek Yogurt Plain 500g", 2.50, 4.29, -0.70)],
        "Personal Care": [("PC-401", "Botanical Shampoo 300ml", 4.20, 8.99, -0.65), ("PC-402", "Moisturizing Face Serum 50ml", 12.00, 24.99, -1.10)],
        "Electronics": [("ELC-501", "Wireless Earbuds Pro", 38.00, 69.99, -1.25), ("ELC-502", "Fast Charging Cable 2m", 5.50, 14.99, -1.20)]
    }

    stores = [
        (101, "Downtown Flagship", "New York, NY", "Northeast"),
        (102, "Suburban Hub", "Paramus, NJ", "Northeast"),
        (103, "Metro Center", "Boston, MA", "Northeast")
    ]

    base_date = datetime.now() - timedelta(days=90)
    rows = []

    for day in range(90):
        cur_date = base_date + timedelta(days=day)
        date_str = cur_date.strftime("%Y-%m-%d")
        dow = cur_date.weekday()
        is_weekend = 1 if dow >= 5 else 0
        temp = round(22 + 5 * math.sin(day / 15.0) + random.gauss(0, 1.5), 1)

        for cat, items in categories.items():
            for sku, name, cost, base_price, beta in items:
                for store_id, sname, city, reg in stores:
                    promo = 1 if (is_weekend and (day + store_id) % 7 == 0) else 0
                    price = round(base_price * (0.88 if promo else 1.0) * random.uniform(0.97, 1.03), 2)
                    comp_price = round(base_price * random.uniform(0.96, 1.05), 2)

                    elasticity_mult = (price / base_price) ** beta
                    season_mult = 1.0 + (0.25 if is_weekend else 0.0) + 0.1 * math.sin(day / 10.0)
                    promo_mult = 1.25 if promo else 1.0
                    base_qty = 25 + (store_id % 10) * 4
                    units = max(2, int(round(base_qty * elasticity_mult * season_mult * promo_mult + random.gauss(0, 3))))
                    inv = max(units * 3 + random.randint(15, 60), 30)

                    rows.append({
                        "date": date_str,
                        "store_id": store_id,
                        "sku": sku,
                        "name": name,
                        "category": cat,
                        "units_sold": units,
                        "price": price,
                        "cost": cost,
                        "promo": promo,
                        "holiday": 1 if cur_date.month in (11, 12) and cur_date.day in (25, 26, 31) else 0,
                        "temp": temp,
                        "competitor_price": comp_price,
                        "inventory": inv
                    })

    df = pd.DataFrame(rows)
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue()

def _refresh_model_store(dataset_name: str, retrain: bool = True):
    """Persist/refresh the demand-model artifact store (joblib).

    retrain=True — full training and benchmark switches: drop this dataset's
    stale artifacts and train ONE pooled "pretrained base" on recent history
    (see shared/model_store.py). The forecasting service then loads
    per-series artifacts or this base.

    retrain=False — quick "predict with the saved model" uploads: KEEP the
    model that is already trained. If any base artifact exists it is reused
    as-is (find_newest_base covers other datasets' bases too); only when
    nothing has ever been trained — a fresh install's very first upload —
    does this fit one now. Returns the model_version being served, or None.

    Non-fatal by design: artifact trouble never fails an upload or switch.
    """
    try:
        import sys
        for p in [Path(__file__).resolve().parents[2], Path("/app"), Path(".")]:
            if (p / "shared").exists() and str(p) not in sys.path:
                sys.path.insert(0, str(p))
        from shared.model_store import find_newest_base, prepare_dataset_dir, save_base
        from shared.forecast_model import make_features

        if not retrain:
            existing = find_newest_base()
            if existing is not None:
                path, bundle = existing
                print(
                    f"[dataset_manager] reusing trained model "
                    f"{bundle.get('model_version')} (saved for '{path.parent.name}') "
                    "- quick upload does not retrain"
                )
                return bundle.get("model_version")
            # Nothing trained anywhere yet: this first upload fits the model.
            prepare_dataset_dir(dataset_name)
        else:
            prepare_dataset_dir(dataset_name)

        conn = connect()
        try:
            cur = conn.cursor()
            cur.execute(placeholder("SELECT MAX(sale_date) FROM fact_sales"))
            row = cur.fetchone()
            if not row:
                return
            # First column, regardless of driver: psycopg dict_row (postgres)
            # has no [0] index — it raised KeyError: 0 — and sqlite Rows do.
            max_date = next(iter(dict(row).values()))
            if not max_date:
                return
            cutoff = (
                datetime.fromisoformat(str(max_date)[:10]) - timedelta(days=120)
            ).strftime("%Y-%m-%d")
            cur.execute(
                placeholder(
                    "SELECT sale_date, units_sold, price, promo, holiday, temp, "
                    "competitor_price, sku, store_id "
                    "FROM fact_sales WHERE sale_date >= ? ORDER BY sale_date "
                    "LIMIT 500000"
                ),
                (cutoff,),
            )
            rows = cur.fetchall()
            if not rows:
                return
            # dict(r) works for both sqlite3.Row and psycopg dict_row.
            df = pd.DataFrame([dict(r) for r in rows])
            parts = []
            for _, g in df.groupby(["sku", "store_id"]):
                f = make_features(
                    g[["sale_date", "units_sold", "price", "promo", "holiday",
                       "temp", "competitor_price"]].copy()
                )
                if len(f) >= 30:
                    parts.append(f)
            if not parts:
                return None
            version = save_base(pd.concat(parts, ignore_index=True), dataset_name)
            print(
                f"[dataset_manager] pretrained base model saved for "
                f"'{dataset_name}' (version {version}, {len(parts)} series pooled)"
            )
            return version
        finally:
            conn.close()
    except Exception as exc:
        print(f"[dataset_manager] model store refresh failed (non-fatal): {exc}")
        return None


def _quick_predict_elasticity(df) -> None:
    """Quick-predict upload: fit only what pricing predictions actually need.

    Writes the SAME log-log panel elasticity artifact the full mining
    pipeline produces (per-SKU betas with empirical-Bayes shrinkage, via the
    shared compute_log_log_panel_elasticity), so the optimizer, approval
    queue, and product pages work immediately — while skipping the
    minutes-long part: STL, K-Means, Isolation Forest, Apriori, and the
    backtest/blend sweeps.

    Artifacts of the dataset this upload replaced are removed first: a stale
    backtest or cluster table must never be presented as this dataset's
    result. Non-fatal — on failure the queue reports "elasticity not
    available" honestly instead of inventing one.
    """
    mining_dir = DATA_DIR / "mining" / "company"
    try:
        shutil.rmtree(mining_dir, ignore_errors=True)
        mining_dir.mkdir(parents=True, exist_ok=True)
        work = df.copy()
        if "cluster" not in work.columns:
            work["cluster"] = 1  # single cluster until full training runs K-Means
        table = compute_log_log_panel_elasticity(work)
        with open(mining_dir / "elasticity.json", "w") as f:
            json.dump(json_safe(table), f, indent=2)
        print(
            f"[dataset_manager] quick predict: elasticity written to {mining_dir} "
            "(mining sweep skipped)"
        )
    except Exception as exc:
        print(f"[dataset_manager] quick-predict elasticity failed (non-fatal): {exc}")


def process_company_dataset_upload(file_content: bytes, filename: str, mode: str = "quick") -> dict:
    """Parse, clean, feature-engineer, and store an uploaded company dataset.

    mode="quick" (default) — the "upload a csv and predict with the model we
    already trained" path: ingest + activate + reuse the saved demand model +
    fit the log-log elasticity the optimizer needs. The minutes-long mining
    sweep (STL, K-Means, Isolation Forest, Apriori, backtests) is skipped.

    mode="full" — the complete training pipeline: mining sweep, clustering,
    backtests, and a fresh pooled base model for this dataset.
    """
    is_excel = filename.lower().endswith((".xlsx", ".xls"))
    try:
        if is_excel:
            df_raw = pd.read_excel(io.BytesIO(file_content))
        else:
            df_raw = pd.read_csv(io.BytesIO(file_content))
    except Exception as e:
        if is_excel:
            # pandas raises engine-level errors like "you must specify an
            # engine manually" — useless to whoever uploaded the file.
            raise ValueError(
                f"'{filename}' has an Excel extension but is not a readable "
                f"workbook ({e}). Re-save it as .xlsx, or export it to .csv "
                "and upload that instead."
            )
        raise ValueError(f"Could not read CSV/Excel file: {e}")

    if df_raw.empty:
        raise ValueError("Uploaded file is empty.")

    # Normalize column names
    col_map = {}
    for col in df_raw.columns:
        c_clean = str(col).strip().lower().replace(" ", "_").replace("-", "_")
        if c_clean in ["date", "sale_date", "timestamp", "trans_date"]:
            col_map[col] = "sale_date"
        elif c_clean in ["sku", "product_id", "item_id", "product", "item"]:
            col_map[col] = "sku"
        elif c_clean in ["store_id", "store", "branch", "location", "location_id"]:
            col_map[col] = "store_id"
        elif c_clean in ["units_sold", "units", "quantity", "qty", "sales_units", "sales"]:
            col_map[col] = "units_sold"
        elif c_clean in ["price", "unit_price", "selling_price"]:
            col_map[col] = "price"
        elif c_clean in ["cost", "unit_cost", "base_cost"]:
            col_map[col] = "cost"
        elif c_clean in ["name", "product_name", "title", "item_name"]:
            col_map[col] = "name"
        elif c_clean in ["category", "dept", "department", "group"]:
            col_map[col] = "category"
        elif c_clean in ["promo", "is_promo", "promotion", "discount_flag"]:
            col_map[col] = "promo"
        elif c_clean in ["holiday", "is_holiday"]:
            col_map[col] = "holiday"
        elif c_clean in ["temp", "temperature"]:
            col_map[col] = "temp"
        elif c_clean in ["competitor_price", "comp_price"]:
            col_map[col] = "competitor_price"
        elif c_clean in ["inventory", "stock", "stock_level", "stock_on_hand"]:
            col_map[col] = "inventory"
        elif c_clean in ["basket_id", "basket", "transaction_id", "invoice_no",
                         "order_id", "receipt_id", "trans_id"]:
            col_map[col] = "basket_id"

    df = df_raw.rename(columns=col_map).copy()

    # Mandatory columns check
    for req in ["sale_date", "sku", "store_id", "units_sold", "price"]:
        if req not in df.columns:
            raise ValueError(f"Required column '{req}' is missing. Detected columns: {list(df.columns)}")

    warnings = []
    # Check date ambiguity
    raw_date_col = next((c for c in df_raw.columns if col_map.get(c) == "sale_date"), None)
    if raw_date_col:
        date_samples = df_raw[raw_date_col].dropna().astype(str).head(50).tolist()
        slash_count = sum(1 for s in date_samples if "/" in s)
        if slash_count > 0:
            warnings.append(
                "Date column uses slash separators ('/'). Parsed using standard datetime heuristics; ensure transactions follow ISO YYYY-MM-DD to avoid day/month ambiguity."
            )

    # Parse and clean dates
    df["sale_date"] = pd.to_datetime(df["sale_date"], errors="coerce")
    df = df.dropna(subset=["sale_date", "sku", "store_id", "units_sold", "price"]).copy()
    if df.empty:
        raise ValueError("No valid rows remaining after filtering missing required values.")

    df["sale_date"] = df["sale_date"].dt.strftime("%Y-%m-%d")
    df["store_id"] = pd.to_numeric(df["store_id"], errors="coerce").fillna(1).astype(int)
    df["sku"] = df["sku"].astype(str).str.strip()
    df["units_sold"] = pd.to_numeric(df["units_sold"], errors="coerce").fillna(1).astype(float)
    df["price"] = pd.to_numeric(df["price"], errors="coerce").fillna(10.0).astype(float)

    # Defaults for optional columns
    if "cost" not in df.columns:
        warnings.append(
            "Cost column was omitted from dataset. Base cost was defaulted to 60% of unit selling price (40% initial margin proxy). For production margin optimization, provide actual wholesale costs."
        )
        df["cost"] = (df["price"] * 0.60).round(2)
    else:
        null_cost_count = int(df["cost"].isna().sum())
        if null_cost_count > 0:
            warnings.append(
                f"{null_cost_count:,} rows had missing cost values and were imputed using 60% of selling price."
            )
        df["cost"] = pd.to_numeric(df["cost"], errors="coerce").fillna(df["price"] * 0.60).astype(float)

    if "name" not in df.columns:
        df["name"] = "Product " + df["sku"]
    if "category" not in df.columns:
        df["category"] = "General Retail"
    if "promo" not in df.columns:
        df["promo"] = 0
    else:
        df["promo"] = pd.to_numeric(df["promo"], errors="coerce").fillna(0).astype(int)
    if "holiday" not in df.columns:
        df["holiday"] = 0
    else:
        df["holiday"] = pd.to_numeric(df["holiday"], errors="coerce").fillna(0).astype(int)
    if "temp" not in df.columns:
        df["temp"] = 24.0
    else:
        df["temp"] = pd.to_numeric(df["temp"], errors="coerce").fillna(24.0).astype(float)
    if "competitor_price" not in df.columns:
        df["competitor_price"] = df["price"]
    else:
        df["competitor_price"] = pd.to_numeric(df["competitor_price"], errors="coerce").fillna(df["price"]).astype(float)
    if "inventory" not in df.columns:
        df["inventory"] = (df["units_sold"] * 3 + 20).round(0)
    else:
        df["inventory"] = pd.to_numeric(df["inventory"], errors="coerce").fillna(50.0).astype(float)
    # basket_id is optional and is deliberately left as-is when absent: it is
    # the one column with no defensible default. A fabricated value would hand
    # the Apriori miner made-up baskets, and an empty string would collapse
    # every row into a single basket. None means "no basket identifier", so
    # run_apriori_association_rules falls back to reconstructed store-day
    # baskets exactly as before.
    if "basket_id" not in df.columns:
        df["basket_id"] = None
        warnings.append(
            "No basket/transaction identifier column was found (accepted: basket_id, "
            "transaction_id, invoice_no, order_id, receipt_id). Association rules will be "
            "reconstructed from store-day demand patterns instead of real transaction baskets."
        )
    else:
        df["basket_id"] = (
            df["basket_id"].astype("string").str.strip().replace({"": None, "nan": None, "None": None})
        )
        missing = int(df["basket_id"].isna().sum())
        if missing:
            warnings.append(
                f"{missing:,} rows had an empty basket/transaction identifier and are excluded "
                "from genuine basket construction (they still contribute to forecasting and pricing)."
            )

    df = df.sort_values(["sku", "store_id", "sale_date"]).reset_index(drop=True)
    df["id"] = range(1, len(df) + 1)

    # 1. Product Aggregation for Initial Schema
    sku_agg = df.groupby("sku").agg(
        avg_units=("units_sold", "mean"),
        std_units=("units_sold", "std"),
        avg_price=("price", "mean"),
        base_cost=("cost", "mean"),
        category=("category", "first"),
        name=("name", "first")
    ).fillna(0).reset_index()
    sku_agg["cluster"] = 1
    df["cluster"] = 1

    # Ingest into DB tables — one connection, one transaction. Every execute()
    # below used to open its own connection and commit immediately, so a
    # failure halfway left the old dataset deleted and the new one partially
    # written, with mining artifacts from the old run. Now nothing is visible
    # until a single commit, and any exception rolls the whole swap back.
    # (Mining runs inside the window too: it only reads the in-memory
    # DataFrame and writes artifact files, so holding the transaction open
    # costs nothing and keeps cluster assignment atomic with the ingest.)
    ingest = connect()
    try:
        execute("DELETE FROM fact_sales", (), conn=ingest)
        execute("DELETE FROM dim_product", (), conn=ingest)
        execute("DELETE FROM dim_store", (), conn=ingest)
        execute("DELETE FROM dim_date", (), conn=ingest)
        execute("DELETE FROM dim_promo", (), conn=ingest)

        # Dim Product
        prod_rows = [
            (r["sku"], r["name"], r["category"], int(r["cluster"]), float(r["base_cost"]), float(r["avg_price"]))
            for _, r in sku_agg.iterrows()
        ]
        execute(placeholder("INSERT INTO dim_product(sku, name, category, cluster, base_cost, list_price) VALUES(?,?,?,?,?,?)"), prod_rows, many=True, conn=ingest)

        # Dim Store
        unique_stores = df[["store_id"]].drop_duplicates()
        store_rows = [(int(sid), f"Store {sid}", f"Location {sid}", "Active Region") for sid in unique_stores["store_id"]]
        execute(placeholder("INSERT INTO dim_store(store_id, name, city, region) VALUES(?,?,?,?)"), store_rows, many=True, conn=ingest)

        # Dim Promo
        execute(placeholder("INSERT INTO dim_promo(promo_id, promo_flag, promo_name) VALUES(?,?,?)"), [(1, 0, "Regular"), (2, 1, "Promotion")], many=True, conn=ingest)

        # Dim Date
        unique_dates = sorted(df["sale_date"].unique())
        date_rows = []
        for d_str in unique_dates:
            dt = datetime.strptime(d_str, "%Y-%m-%d").date()
            date_rows.append((dt, dt.weekday(), dt.strftime("%A"), dt.month, dt.year, 0))
        execute(placeholder("INSERT INTO dim_date(date_value, day_of_week, day_name, month, year, is_holiday) VALUES(?,?,?,?,?,?)"), date_rows, many=True, conn=ingest)

        # Fact Sales
        sales_tuples = [
            (
                int(r["id"]), r["sale_date"], int(r["store_id"]), str(r["sku"]),
                float(r["units_sold"]), float(r["price"]), float(r["cost"]),
                int(r["promo"]), int(r["holiday"]), float(r["temp"]),
                0.0, float(r["competitor_price"]), float(r["inventory"]),
                None if (r.get("basket_id") is None or pd.isna(r.get("basket_id"))) else str(r.get("basket_id"))
            )
            for _, r in df.iterrows()
        ]
        batch_size = 5000
        for i in range(0, len(sales_tuples), batch_size):
            execute(
                placeholder("INSERT INTO fact_sales(id, sale_date, store_id, sku, units_sold, price, cost, promo, holiday, temp, precipitation, competitor_price, inventory, basket_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)"),
                sales_tuples[i:i + batch_size],
                many=True,
                conn=ingest
            )

        if mode == "full":
            # Run standardized mining pipeline (STL, K-Means silhouette, Panel Elasticity, IsoForest on residuals, Apriori)
            company_mining_dir = DATA_DIR / "mining" / "company"
            mining_summary = run_mining("company", df_sales=df, conn=ingest, out_dir=company_mining_dir)
            anomaly_count = int(mining_summary.get("anomalies", 0))
            association_rules_count = int(mining_summary.get("association_rules", 0))

            # Update dim_product with K-Means assigned clusters — same transaction.
            clusters_file = company_mining_dir / "product_clusters.csv"
            if clusters_file.exists():
                cl_df = pd.read_csv(clusters_file)
                for _, cl_row in cl_df.iterrows():
                    execute(
                        placeholder("UPDATE dim_product SET cluster=? WHERE sku=?"),
                        (int(cl_row["cluster"]), str(cl_row["sku"])),
                        conn=ingest
                    )

        ingest.commit()
    except Exception:
        # Upload fails all-or-nothing: dims/facts/cluster assignments revert
        # and the previous dataset stays exactly as it was. Mining artifact
        # files already written to data/mining/company/ are orphaned but
        # unused (the active dataset did not change).
        ingest.rollback()
        raise
    finally:
        ingest.close()

    if mode == "quick":
        # Predict path: no mining sweep. Fit only the log-log elasticity the
        # optimizer needs, and drop artifacts of the dataset this upload
        # replaced so none of its backtests or clusters can be presented as
        # this dataset's results. Nothing ran → nothing detected: null (not a
        # fabricated "0 anomalies", which would read as a clean scan).
        anomaly_count = None
        association_rules_count = None
        _quick_predict_elasticity(df)

    # Update app settings FIRST: recommendation generation below resolves
    # elasticity through get_active_mining_dir(), which reads `active_dataset`.
    # Setting it afterwards pointed the lookup at the dataset we were just
    # replacing.
    dataset_name = Path(filename).stem.replace("_", " ").replace("-", " ").title() or "Company Dataset"
    set_active_dataset_meta(
        active="company",
        name=dataset_name,
        description=f"Custom enterprise dataset uploaded with {len(df):,} transactions, {len(sku_agg)} SKUs across {len(unique_stores)} stores.",
        extra={
            "filename": filename,
            "rows": len(df),
            "skus": len(sku_agg),
            "stores": len(unique_stores),
            "date_start": unique_dates[0],
            "date_end": unique_dates[-1],
            "anomalies": anomaly_count
        }
    )

    # Build the approval queue through the same optimizer path the manager's
    # "Regenerate" button uses. This replaces an inline heuristic that set
    # `rec_p = price * 1.04` (or `* 0.96`) and then labelled the row
    # "Company optimizer: ..." — it never called the optimizer, hardcoded
    # objective="revenue", and fell back to an invented `beta=-1.0, se=0.08`
    # for any SKU the elasticity fit had not covered.
    regen = {"generated": 0, "failed": []}
    try:
        regen = regenerate_recommendations("company_etl@retail.ai")
    except Exception as exc:
        warnings.append(f"Approval queue could not be regenerated from the optimizer: {exc}")
    if regen.get("failed"):
        detail = "; ".join(
            f"{f.get('sku')}: {f.get('error')}" for f in regen["failed"][:5]
        )
        warnings.append(
            f"{len(regen['failed'])} SKU(s) could not be priced by the optimizer and were left out "
            f"of the approval queue rather than given a placeholder recommendation — {detail}"
        )

    # Persist (or, for quick uploads, reuse) the trained demand model —
    # per-series artifacts are written lazily on first forecast; the pooled
    # base is trained only when full training runs or nothing exists yet.
    model_version = _refresh_model_store(dataset_name, retrain=(mode == "full"))

    return {
        "status": "success",
        "message": f"Successfully ingested {len(df):,} company sales rows.",
        "filename": filename,
        "training_mode": mode,
        "model_version": model_version,
        "rows_ingested": len(df),
        "skus_count": len(sku_agg),
        "stores_count": len(unique_stores),
        "date_range": f"{unique_dates[0]} to {unique_dates[-1]}",
        "clusters_assigned": len(sku_agg["cluster"].unique()),
        "anomalies_detected": anomaly_count,
        "association_rules_found": association_rules_count,
        "warnings": warnings,
        "active_dataset": "company"
    }

def switch_to_walmart_benchmark() -> dict:
    """Reload the Walmart benchmark dataset into the database."""
    norm_csv = DATA_DIR / "walmart_normalized_sales.csv"
    if not norm_csv.exists():
        raw_csv = DATA_DIR / "walmart_sales.csv"
        if not raw_csv.exists():
            raise FileNotFoundError("Walmart dataset file not found.")

    WALMART_STORES = [
        (1, "Bentonville Supercenter", "Bentonville, AR", "South"),
        (2, "Rogers Hypermarket", "Rogers, AR", "South"),
        (3, "Fayetteville Center", "Fayetteville, AR", "South"),
        (4, "Springfield Supercenter", "Springfield, MO", "Midwest"),
        (5, "Little Rock Metro", "Little Rock, AR", "South"),
        (6, "Fort Smith Center", "Fort Smith, AR", "South"),
        (7, "Dallas North Mega", "Dallas, TX", "South"),
        (8, "Houston Galleria", "Houston, TX", "South"),
        (9, "Atlanta Peachtree", "Atlanta, GA", "Southeast"),
        (10, "Charlotte South", "Charlotte, NC", "Southeast")
    ]

    WALMART_PRODUCTS = [
        ("WMT-GRO-01", "Great Value Organic Food Staples", "Food & Grocery", 1, 3.20, 4.99),
        ("WMT-BEV-02", "Sparkling Refreshment & Soda 12pk", "Beverages", 2, 3.80, 5.99),
        ("WMT-SNK-03", "Artisan Snack Bites & Confectionery", "Snacks", 3, 2.45, 3.99),
        ("WMT-HME-04", "Ultra Absorbent Paper & Cleaning", "Household Essentials", 1, 9.60, 14.99),
        ("WMT-ELC-05", "Onn Ultra HD Audio & Tech Accessories", "Electronics", 4, 52.00, 79.99),
        ("WMT-APP-06", "George Seasonal Apparel & Footwear", "Apparel & Shoes", 2, 14.80, 24.99),
        ("WMT-HLT-07", "Equate Advanced Healthcare & Pharmacy", "Health & Wellness", 1, 6.10, 9.99),
        ("WMT-TOY-08", "Interactive Kids Tech & Family Toys", "Toys & Entertainment", 3, 11.50, 18.99),
        ("WMT-AUT-09", "HyperTough Heavy-Duty Hardware & Auto", "Hardware & Auto", 4, 17.50, 28.49),
        ("WMT-BAK-10", "Fresh Daily Artisan Bread & Bakery", "Bakery & Deli", 3, 3.80, 6.29)
    ]

    df_sales = pd.read_csv(norm_csv)

    execute("DELETE FROM fact_sales", ())
    execute("DELETE FROM dim_product", ())
    execute("DELETE FROM dim_store", ())
    execute("DELETE FROM dim_date", ())
    execute("DELETE FROM dim_promo", ())

    # Dim Store
    execute(placeholder("INSERT INTO dim_store(store_id, name, city, region) VALUES(?,?,?,?)"), WALMART_STORES, many=True)

    # Dim Product
    execute(placeholder("INSERT INTO dim_product(sku, name, category, cluster, base_cost, list_price) VALUES(?,?,?,?,?,?)"), WALMART_PRODUCTS, many=True)

    # Dim Promo
    execute(placeholder("INSERT INTO dim_promo(promo_id, promo_flag, promo_name) VALUES(?,?,?)"), [(1, 0, "Everyday Low Price"), (2, 1, "Rollback / Promotional")], many=True)

    # Dim Date
    unique_dates = sorted(df_sales["sale_date"].unique())
    date_rows = []
    for d_str in unique_dates:
        dt = datetime.strptime(d_str, "%Y-%m-%d").date()
        date_rows.append((dt, dt.weekday(), dt.strftime("%A"), dt.month, dt.year, 1 if dt.month in (10, 11, 12) and dt.day in (25, 26, 31) else 0))
    execute(placeholder("INSERT INTO dim_date(date_value, day_of_week, day_name, month, year, is_holiday) VALUES(?,?,?,?,?,?)"), date_rows, many=True)

    # Fact Sales
    sales_tuples = [
        (
            int(r["id"]), r["sale_date"], int(r["store_id"]), str(r["sku"]),
            float(r["units_sold"]), float(r["price"]), float(r["cost"]),
            int(r["promo"]), int(r["holiday"]), float(r["temp"]),
            float(r.get("precipitation", 0.0)), float(r["competitor_price"]), float(r["inventory"])
        )
        for _, r in df_sales.iterrows()
    ]
    batch_size = 5000
    for i in range(0, len(sales_tuples), batch_size):
        execute(
            placeholder("INSERT INTO fact_sales(id, sale_date, store_id, sku, units_sold, price, cost, promo, holiday, temp, precipitation, competitor_price, inventory) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)"),
            sales_tuples[i:i + batch_size],
            many=True
        )

    # Execute standardized mining pipeline for walmart
    walmart_mining_dir = DATA_DIR / "mining" / "walmart"
    run_mining("walmart", df_sales=df_sales, out_dir=walmart_mining_dir)

    # Update app settings FIRST: every consumer below resolves elasticity via
    # get_active_mining_dir(), which reads `active_dataset`. Setting it after
    # regenerating meant a switch away from an uploaded dataset rebuilt the
    # queue against the OLD dataset's elasticity file — every WMT-* SKU missed,
    # and (before elasticity_for stopped defaulting) the queue came back as ten
    # confident "hold ... (β=-1.00 ± 0.10)" rows.
    set_active_dataset_meta(
        active="walmart",
        name="Synthetic Walmart-style benchmark",
        description="Synthetic Walmart-style benchmark (100,100 transactions, 10 SKUs, 10 stores).",
        extra={
            "rows": len(df_sales),
            "skus": 10,
            "stores": 10
        }
    )

    # Build the approval queue from the pricing optimizer.
    # This replaces the old `sample_recs` literal block: those five tuples were
    # never produced by the optimizer, so their beta +/- 1 SE robustness rule
    # never ran, their "caps" were arbitrary (+6.9% / +6.3% raises against
    # exactly -5.0% cuts) and their reason text was static prose.
    # On failure the queue is left empty rather than re-seeded with fiction.
    try:
        regenerate_recommendations("system@retail.ai")
    except Exception as exc:
        print(f"[dataset_manager] recommendation regeneration failed: {exc}")

    # Persist the trained demand model for the benchmark dataset (pooled base
    # now; per-series artifacts on first forecast after switch).
    _refresh_model_store("Synthetic Walmart-style benchmark")

    return {
        "status": "success",
        "message": "Switched active workspace to Synthetic Walmart-style benchmark dataset.",
        "active_dataset": "walmart",
        "name": "Synthetic Walmart-style benchmark",
        "rows_count": len(df_sales),
        "skus_count": 10,
        "stores_count": 10
    }


def switch_to_m5_dataset() -> dict:
    """Load the Real M5 Walmart Dataset (Kaggle) into the database."""
    m5_csv = DATA_DIR / "m5" / "m5_foods3_daily.csv"
    if not m5_csv.exists():
        raise FileNotFoundError(f"M5 dataset file not found at {m5_csv}")

    M5_STORES = [
        (1, "CA_1 Los Angeles Supercenter", "Los Angeles, CA", "West"),
        (2, "CA_2 East Los Angeles", "Los Angeles, CA", "West"),
        (3, "CA_3 Orange County Center", "Anaheim, CA", "West"),
        (4, "CA_4 San Diego Center", "San Diego, CA", "West"),
        (5, "TX_1 Dallas North Supercenter", "Dallas, TX", "South"),
        (6, "TX_2 Houston Galleria", "Houston, TX", "South"),
        (7, "TX_3 Austin Tech Center", "Austin, TX", "South"),
        (8, "WI_1 Milwaukee Metro", "Milwaukee, WI", "Midwest"),
        (9, "WI_2 Green Bay Center", "Green Bay, WI", "Midwest"),
        (10, "WI_3 Madison Supercenter", "Madison, WI", "Midwest"),
    ]

    M5_PRODUCT_NAMES = {
        "FOODS_3_002": ("Organic Gala Apples (1 lb)", "Produce & Fruits", 3, 1.50, 2.51),
        "FOODS_3_007": ("Fresh Bananas Bundle", "Produce & Fruits", 2, 0.12, 0.21),
        "FOODS_3_008": ("Whole Grain Oats (500g)", "Pantry & Grains", 1, 0.44, 0.73),
        "FOODS_3_014": ("Greek Yogurt Plain (32oz)", "Dairy & Refrigerated", 1, 1.19, 1.98),
        "FOODS_3_020": ("Grade A Whole Milk (1 Gallon)", "Dairy & Refrigerated", 2, 0.56, 0.94),
        "FOODS_3_021": ("Almond Milk Unsweetened", "Dairy & Refrigerated", 1, 1.49, 2.48),
        "FOODS_3_023": ("Extra Virgin Olive Oil (500ml)", "Pantry & Grains", 1, 2.39, 3.98),
        "FOODS_3_026": ("Organic Baby Spinach Salad", "Produce & Vegetables", 1, 1.19, 1.98),
        "FOODS_3_030": ("Large Brown Eggs 12pk", "Dairy & Refrigerated", 2, 0.81, 1.35),
        "FOODS_3_037": ("Artisan Sourdough Loaf", "Bakery & Bread", 1, 1.50, 2.49),
        "FOODS_3_039": ("Wild Caught Salmon Fillet", "Meat & Seafood", 1, 2.39, 3.98),
        "FOODS_3_041": ("Dark Roast Ground Coffee (12oz)", "Beverages & Coffee", 3, 1.79, 2.98),
        "FOODS_3_042": ("Shredded Cheddar Cheese (16oz)", "Dairy & Refrigerated", 2, 1.01, 1.68),
        "FOODS_3_054": ("Pure Maple Syrup Grade A", "Pantry & Condiments", 1, 1.29, 2.15),
        "FOODS_3_059": ("Dark Chocolate Almond Bar 3pk", "Snacks & Sweets", 3, 1.20, 2.01),
    }

    df_raw = pd.read_csv(m5_csv)
    target_skus = list(M5_PRODUCT_NAMES.keys())
    df_sub = df_raw[df_raw["sku"].isin(target_skus)].copy()
    max_d = pd.to_datetime(df_sub["sale_date"]).max()
    min_d = max_d - pd.Timedelta(days=200)
    df_sales = df_sub[pd.to_datetime(df_sub["sale_date"]) >= min_d].copy().reset_index(drop=True)
    df_sales["id"] = range(1, len(df_sales) + 1)
    df_sales["cost"] = (df_sales["price"] * 0.60).round(2)
    df_sales["competitor_price"] = (df_sales["price"] * 1.02).round(2)
    df_sales["inventory"] = 150.0
    df_sales["temp"] = 68.0
    df_sales["precipitation"] = 0.0

    execute("DELETE FROM fact_sales", ())
    execute("DELETE FROM dim_product", ())
    execute("DELETE FROM dim_store", ())
    execute("DELETE FROM dim_date", ())
    execute("DELETE FROM dim_promo", ())

    # Stores
    execute(placeholder("INSERT INTO dim_store(store_id, name, city, region) VALUES(?,?,?,?)"), M5_STORES, many=True)

    # Products
    prod_rows = [
        (sku, name, cat, clus, cost, price)
        for sku, (name, cat, clus, cost, price) in M5_PRODUCT_NAMES.items()
    ]
    execute(placeholder("INSERT INTO dim_product(sku, name, category, cluster, base_cost, list_price) VALUES(?,?,?,?,?,?)"), prod_rows, many=True)

    # Promos
    execute(placeholder("INSERT INTO dim_promo(promo_id, promo_flag, promo_name) VALUES(?,?,?)"), [(1, 0, "Regular Shelf Price"), (2, 1, "SNAP / Event Promotion")], many=True)

    # Dates
    unique_dates = sorted(df_sales["sale_date"].unique())
    date_rows = []
    for d_str in unique_dates:
        dt = datetime.strptime(str(d_str)[:10], "%Y-%m-%d").date()
        date_rows.append((dt, dt.weekday(), dt.strftime("%A"), dt.month, dt.year, 1 if dt.month in (10, 11, 12) and dt.day in (25, 26, 31) else 0))
    execute(placeholder("INSERT INTO dim_date(date_value, day_of_week, day_name, month, year, is_holiday) VALUES(?,?,?,?,?,?)"), date_rows, many=True)

    # Fact Sales
    sales_tuples = [
        (
            int(r["id"]), str(r["sale_date"])[:10], int(r["store_id"]), str(r["sku"]),
            float(r["units_sold"]), float(r["price"]), float(r["cost"]),
            int(r.get("promo", 0)), int(r.get("holiday", 0)), float(r.get("temp", 68.0)),
            float(r.get("precipitation", 0.0)), float(r.get("competitor_price", r["price"])), float(r.get("inventory", 100.0))
        )
        for _, r in df_sales.iterrows()
    ]
    batch_size = 5000
    for i in range(0, len(sales_tuples), batch_size):
        execute(
            placeholder("INSERT INTO fact_sales(id, sale_date, store_id, sku, units_sold, price, cost, promo, holiday, temp, precipitation, competitor_price, inventory) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)"),
            sales_tuples[i:i + batch_size],
            many=True
        )

    m5_mining_dir = DATA_DIR / "mining" / "m5"
    m5_mining_dir.mkdir(parents=True, exist_ok=True)
    if not (m5_mining_dir / "elasticity.json").exists():
        run_mining("m5", df_sales=df_sales, out_dir=m5_mining_dir)

    set_active_dataset_meta(
        active="m5",
        name="Real M5 Walmart Dataset (Kaggle)",
        description="Real M5 Kaggle Dataset: 842k daily sales across 10 Walmart stores with SNAP promos and event calendars.",
        extra={
            "rows": len(df_sales),
            "skus": len(target_skus),
            "stores": 10,
            "currency": "USD"
        }
    )

    try:
        regenerate_recommendations("system@retail.ai")
    except Exception as exc:
        print(f"[dataset_manager] M5 recommendation regeneration failed: {exc}")

    _refresh_model_store("Real M5 Walmart Dataset (Kaggle)")

    return {
        "status": "success",
        "message": "Switched active workspace to Real M5 Walmart Dataset (Kaggle).",
        "active_dataset": "m5",
        "name": "Real M5 Walmart Dataset (Kaggle)",
        "rows_count": len(df_sales),
        "skus_count": len(target_skus),
        "stores_count": 10
    }


# Wrap dataset-mutating entry points AFTER their definitions so the
# public names imported by main.py are the serialized versions.
process_company_dataset_upload = _serialized_dataset_op(process_company_dataset_upload)
switch_to_walmart_benchmark = _serialized_dataset_op(switch_to_walmart_benchmark)
switch_to_m5_dataset = _serialized_dataset_op(switch_to_m5_dataset)

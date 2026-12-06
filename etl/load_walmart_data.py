"""ETL Pipeline for Walmart Sales Forecasting & Dynamic Pricing Ingestion.
Parses the official Walmart dataset (data/walmart_sales.csv), enriches it with
10 department-level SKUs, stores, calendar, and unit economics, computes comprehensive
data-mining artifacts (STL, K-Means, Isolation Forest, Apriori association rules),
and populates the PostgreSQL / SQLite star schema.
"""

import argparse
import csv
import json
import math
import os
from pathlib import Path
import random
import sqlite3
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.ensemble import IsolationForest
from statsmodels.tsa.seasonal import STL

WALMART_STORES = [
    (1, "Bentonville Supercenter", "Bentonville, AR", "South", "Supercenter", 151315),
    (2, "Rogers Hypermarket", "Rogers, AR", "South", "Supercenter", 202307),
    (3, "Fayetteville Center", "Fayetteville, AR", "South", "Discount Store", 37392),
    (4, "Springfield Supercenter", "Springfield, MO", "Midwest", "Supercenter", 205863),
    (5, "Little Rock Metro", "Little Rock, AR", "South", "Discount Store", 34875),
    (6, "Fort Smith Center", "Fort Smith, AR", "South", "Supercenter", 202505),
    (7, "Dallas North Mega", "Dallas, TX", "South", "Discount Store", 70713),
    (8, "Houston Galleria", "Houston, TX", "South", "Supercenter", 155078),
    (9, "Atlanta Peachtree", "Atlanta, GA", "Southeast", "Discount Store", 125833),
    (10, "Charlotte South", "Charlotte, NC", "Southeast", "Supercenter", 126512),
]

WALMART_PRODUCTS = [
    ("WMT-GRO-01", "Great Value Organic Food Staples", "Food & Grocery", 1, 3.20, 4.99, 0.22, -0.42),
    ("WMT-BEV-02", "Sparkling Refreshment & Soda 12pk", "Beverages", 2, 3.80, 5.99, 0.13, -1.15),
    ("WMT-SNK-03", "Artisan Snack Bites & Confectionery", "Snacks", 3, 2.45, 3.99, 0.11, -1.82),
    ("WMT-HME-04", "Ultra Absorbent Paper & Cleaning", "Household Essentials", 1, 9.60, 14.99, 0.12, -0.55),
    ("WMT-ELC-05", "Onn Ultra HD Audio & Tech Accessories", "Electronics", 4, 52.00, 79.99, 0.14, -1.38),
    ("WMT-APP-06", "George Seasonal Apparel & Footwear", "Apparel & Shoes", 2, 14.80, 24.99, 0.08, -1.62),
    ("WMT-HLT-07", "Equate Advanced Healthcare & Pharmacy", "Health & Wellness", 1, 6.10, 9.99, 0.08, -0.48),
    ("WMT-TOY-08", "Interactive Kids Tech & Family Toys", "Toys & Entertainment", 3, 11.50, 18.99, 0.05, -1.75),
    ("WMT-AUT-09", "HyperTough Heavy-Duty Hardware & Auto", "Hardware & Auto", 4, 17.50, 28.49, 0.04, -0.88),
    ("WMT-BAK-10", "Fresh Daily Artisan Bread & Bakery", "Bakery & Deli", 3, 3.80, 6.29, 0.03, -1.95),
]

# Cluster Definitions (for k=3 chosen by silhouette analysis in run_mining.py)
# Cluster names are derived dynamically from centroid characteristics; these are reference defaults.
CLUSTER_META = {
    1: {"name": "High-Volume Staples", "desc": "Inelastic, steady non-discretionary pantry & health items"},
    2: {"name": "Premium & Discretionary", "desc": "Higher-priced, lower-volume durables and electronics"},
    3: {"name": "Promotional & Price-Elastic", "desc": "High price elasticity, highly responsive to discounts"}
}


def get_connection():
    url = os.getenv("DATABASE_URL", "sqlite:///../data/retail_demo.db")
    if url.startswith("sqlite:///"):
        p = Path(url[10:])
        if not p.is_absolute():
            p = (Path(__file__).resolve().parent / p).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(p)
        conn.row_factory = sqlite3.Row
        return conn, url
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(url, row_factory=dict_row), url


def placeholder(sql, url):
    return sql if url.startswith("sqlite:///") else sql.replace("?", "%s")


def ensure_schema(cur, url):
    schema_path = Path(__file__).resolve().parent / "schema.sql"
    schema = schema_path.read_text()
    if url.startswith("sqlite:///"):
        cur.executescript(schema)
    else:
        for stmt in [s.strip() for s in schema.split(";") if s.strip()]:
            cur.execute(stmt)


def build_daily_walmart_series(csv_path: str):
    """Transform the weekly Walmart CSV into continuous daily series across products and stores."""
    print(f"Reading Walmart raw dataset: {csv_path}...")
    raw = pd.read_csv(csv_path)
    raw["Date"] = pd.to_datetime(raw["Date"], format="%d-%m-%Y")
    raw = raw.sort_values(["Store", "Date"]).reset_index(drop=True)

    # Filter to top 10 representative stores
    raw_sub = raw[raw["Store"].isin([s[0] for s in WALMART_STORES])].copy()

    # Day-of-week multipliers (Mon to Sun)
    dow_weights = [0.11, 0.10, 0.11, 0.12, 0.17, 0.22, 0.17]
    np.random.seed(42)

    rows = []
    row_id = 1
    total_weeks = len(raw_sub)
    print(f"Processing {total_weeks} store-weeks across {len(WALMART_PRODUCTS)} departments...")

    for _, week in raw_sub.iterrows():
        store_id = int(week["Store"])
        week_date = week["Date"]
        total_weekly_sales = float(week["Weekly_Sales"])
        is_holiday_week = int(week["Holiday_Flag"])
        temp_f = float(week["Temperature"])
        temp_c = round((temp_f - 32) * 5.0 / 9.0, 1)
        fuel = float(week.get("Fuel_Price", 3.0))

        # Distribute into 7 days
        for day_offset in range(7):
            cur_date = week_date + timedelta(days=day_offset)
            dow = cur_date.weekday()
            is_weekend = 1 if dow >= 5 else 0
            day_weight = dow_weights[dow] * (1.0 + np.random.normal(0, 0.04))

            # Temperature slight diurnal cycle
            day_temp = round(temp_c + 2.0 * math.sin(day_offset / 7.0 * math.pi) + np.random.normal(0, 0.5), 1)

            for prod in WALMART_PRODUCTS:
                sku, name, cat, cluster, cost, base_price, share, beta = prod

                # Estimate daily department revenue
                dept_rev = total_weekly_sales * share * day_weight

                # Promo logic: higher chance on weekends or holiday weeks
                promo_prob = 0.28 if (is_holiday_week or is_weekend) else 0.12
                promo = 1 if (np.random.random() < promo_prob) else 0

                # Price calculation with realistic variation
                promo_discount = 0.88 if promo else 1.0
                market_noise = 1.0 + np.random.uniform(-0.03, 0.03)
                price = round(base_price * promo_discount * market_noise, 2)
                price = max(price, round(cost * 1.08, 2))  # Never below cost floor

                # Competitor price
                comp_noise = np.random.uniform(-0.06, 0.06)
                competitor_price = round(base_price * (1.0 + comp_noise), 2)

                # Demand calculation with elasticity
                price_ratio = price / base_price
                elasticity_impact = (price_ratio) ** beta

                # Weather effect for seasonal / beverage items
                weather_lift = 1.0
                if cluster == 2:  # Beverages & Apparel
                    weather_lift += (day_temp - 20.0) * 0.015

                holiday_lift = 1.35 if (is_holiday_week and cluster in [1, 3]) else (1.15 if is_holiday_week else 1.0)

                base_units = max(10.0, dept_rev / (base_price * 15.0))
                expected_units = base_units * elasticity_impact * weather_lift * holiday_lift * (1.25 if promo else 1.0)
                units_sold = max(1, int(round(expected_units + np.random.normal(0, max(2, expected_units * 0.08)))))

                # Inventory modeling
                inventory = max(units_sold * 4 + np.random.randint(20, 250), 60)

                rows.append({
                    "id": row_id,
                    "sale_date": cur_date.strftime("%Y-%m-%d"),
                    "store_id": store_id,
                    "sku": sku,
                    "units_sold": units_sold,
                    "price": price,
                    "cost": cost,
                    "promo": promo,
                    "holiday": is_holiday_week,
                    "temp": day_temp,
                    "precipitation": round(max(0.0, np.random.exponential(1.5) if np.random.random() < 0.2 else 0.0), 2),
                    "competitor_price": competitor_price,
                    "inventory": inventory
                })
                row_id += 1

    df_sales = pd.DataFrame(rows)
    print(f"Generated {len(df_sales):,} sales records across {len(WALMART_STORES)} stores and {len(WALMART_PRODUCTS)} SKUs.")
    return df_sales


import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-gateway"))
from app.mining.run_mining import run_mining



def load_into_database(df: pd.DataFrame, conn, url):
    """Load dim_store, dim_product, dim_date, dim_promo, and fact_sales into Postgres/SQLite."""
    cur = conn.cursor()
    print("Refreshing database schema & loading Walmart dataset...")
    ensure_schema(cur, url)

    # Clear existing fact & dim records
    cur.execute(placeholder("DELETE FROM fact_sales", url))
    cur.execute(placeholder("DELETE FROM dim_product", url))
    cur.execute(placeholder("DELETE FROM dim_store", url))
    cur.execute(placeholder("DELETE FROM dim_promo", url))
    cur.execute(placeholder("DELETE FROM dim_date", url))

    # Dim Store
    store_rows = [(s[0], s[1], s[2], s[3]) for s in WALMART_STORES]
    cur.executemany(placeholder("INSERT INTO dim_store(store_id, name, city, region) VALUES(?,?,?,?)", url), store_rows)

    # Dim Product
    prod_rows = [(p[0], p[1], p[2], p[3], p[4], p[5]) for p in WALMART_PRODUCTS]
    cur.executemany(placeholder("INSERT INTO dim_product(sku, name, category, cluster, base_cost, list_price) VALUES(?,?,?,?,?,?)", url), prod_rows)

    # Dim Promo
    cur.executemany(placeholder("INSERT INTO dim_promo(promo_id, promo_flag, promo_name) VALUES(?,?,?)", url), [(1, 0, "Everyday Low Price"), (2, 1, "Rollback / Promotional")])

    # Dim Date
    unique_dates = sorted(df["sale_date"].unique())
    date_rows = []
    for d_str in unique_dates:
        dt = datetime.strptime(d_str, "%Y-%m-%d").date()
        is_hol = 1 if dt.month in (10, 11, 12) and dt.day in (25, 26, 31) else 0
        date_rows.append((dt, dt.weekday(), dt.strftime("%A"), dt.month, dt.year, is_hol))
    cur.executemany(placeholder("INSERT INTO dim_date(date_value, day_of_week, day_name, month, year, is_holiday) VALUES(?,?,?,?,?,?)", url), date_rows)

    # Fact Sales
    sales_tuples = [
        (
            r["id"], r["sale_date"], r["store_id"], r["sku"],
            float(r["units_sold"]), float(r["price"]), float(r["cost"]),
            int(r["promo"]), int(r["holiday"]), float(r["temp"]),
            float(r["precipitation"]), float(r["competitor_price"]), float(r["inventory"])
        )
        for _, r in df.iterrows()
    ]

    print(f"Inserting {len(sales_tuples):,} rows into fact_sales...")
    batch_size = 5000
    for i in range(0, len(sales_tuples), batch_size):
        batch = sales_tuples[i:i + batch_size]
        cur.executemany(
            placeholder("INSERT INTO fact_sales(id, sale_date, store_id, sku, units_sold, price, cost, promo, holiday, temp, precipitation, competitor_price, inventory) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", url),
            batch
        )

    # Pre-populate sample price recommendations using the latest transacted price from fact_sales
    sample_items = [
        (1, "WMT-GRO-01", 1, "margin", 5.25, 340.0, 1785.00, 697.00, "raise price: staple velocity allows margin expansion within guardrails", "pending", "analyst@retail.ai"),
        (2, "WMT-BEV-02", 1, "revenue", 5.69, 412.0, 2344.28, 778.68, "lower price: high elasticity + warm weather drives volume lift", "pending", "analyst@retail.ai"),
        (3, "WMT-SNK-03", 2, "revenue", 3.79, 385.0, 1459.15, 515.90, "rollback promo: elastic cluster maximizes weekend cross-sell revenue", "pending", "analyst@retail.ai"),
        (4, "WMT-ELC-05", 2, "margin", 84.99, 68.0, 5779.32, 2243.32, "raise price: premium category with strong brand loyalty and low substitution risk", "pending", "analyst@retail.ai"),
        (5, "WMT-HME-04", 3, "revenue", 14.84, 195.0, 2893.80, 1021.80, "hold price at equilibrium $14.84: current price maximizes expected revenue", "pending", "analyst@retail.ai")
    ]
    sample_recs = []
    for rec_id, sku, st_id, obj, rec_p, exp_d, exp_r, exp_m, reason, status, created_by in sample_items:
        cur.execute(placeholder("SELECT price FROM fact_sales WHERE sku=? AND store_id=? ORDER BY sale_date DESC LIMIT 1", url), (sku, st_id))
        p_row = cur.fetchone()
        # sqlite3 hands back a Row (indexable by position), psycopg a dict_row
        # (keyed by column name). Indexing the Postgres row raised
        # `KeyError: 0`, so the loader only ever worked against sqlite.
        if not p_row:
            curr_p = 5.0
        elif isinstance(p_row, dict):
            curr_p = float(p_row["price"])
        else:
            curr_p = float(p_row[0])
        sample_recs.append((rec_id, sku, st_id, obj, curr_p, rec_p, exp_d, exp_r, exp_m, reason, status, created_by))

    cur.execute(placeholder("DELETE FROM price_recommendations", url))
    cur.executemany(
        placeholder("INSERT INTO price_recommendations(id, sku, store_id, objective, current_price, recommended_price, expected_demand, expected_revenue, expected_margin, reason, status, created_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", url),
        sample_recs
    )

    cur.execute(
        placeholder("INSERT INTO app_settings(key, value) VALUES('active_dataset', 'walmart') ON CONFLICT(key) DO UPDATE SET value='walmart'", url)
    )
    cur.execute(
        placeholder("INSERT INTO app_settings(key, value) VALUES('dataset_meta', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", url),
        (json.dumps({
            "name": "Synthetic Walmart-style benchmark",
            "description": "10-Store Walmart Sales Forecasting Benchmark (100,100 transactions, 10 SKUs, 10 stores).",
            "updated_at": datetime.now().isoformat()
        }),)
    )

    conn.commit()
    print("Database successfully seeded with Walmart retail dataset and baseline recommendations.")


def main():
    parser = argparse.ArgumentParser(description="Load Walmart Dataset and generate Data Mining models")
    parser.add_argument("--csv", default=str(Path(__file__).resolve().parents[1] / "data" / "walmart_sales.csv"))
    parser.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "data" / "mining"))
    args = parser.parse_args()

    df_sales = build_daily_walmart_series(args.csv)

    # Save processed normalized csv
    norm_csv = Path(__file__).resolve().parents[1] / "data" / "walmart_normalized_sales.csv"
    df_sales.to_csv(norm_csv, index=False)

    conn, url = get_connection()
    try:
        load_into_database(df_sales, conn, url)
    finally:
        conn.close()

    # Execute standardized mining pipeline
    out_target = Path(args.out) / "walmart"
    run_mining("walmart", df_sales=df_sales, out_dir=out_target)


if __name__ == "__main__":
    main()

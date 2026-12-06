from datetime import date, timedelta
import math
import random


def seed_demo(conn):
    random.seed(42)
    products = []
    categories = ["Beverages", "Snacks", "Home Care", "Personal Care", "Staples", "Grocery"]
    for i in range(1, 19):
        cluster = (i - 1) % 3 + 1
        category = categories[(i - 1) % len(categories)]
        price = round(40 + (i * 7) % 80 + cluster * 8, 2)
        cost = round(price * (0.52 + 0.03 * ((i - 1) % 4)), 2)
        products.append((f"SKU-{i:03d}", f"Demo Product {i:02d}", category, cluster, cost, price))

    stores = [
        (1, "Koramangala", "Bengaluru", "South"),
        (2, "Indiranagar", "Bengaluru", "South"),
        (3, "Whitefield", "Bengaluru", "East"),
    ]

    is_sqlite = conn.__class__.__module__.startswith("sqlite3")
    ph = lambda s: s if is_sqlite else s.replace("?", "%s")
    cur = conn.cursor()
    cur.executemany(ph("INSERT INTO dim_product(sku,name,category,cluster,base_cost,list_price) VALUES(?,?,?,?,?,?)"), products)
    cur.executemany(ph("INSERT INTO dim_store(store_id,name,city,region) VALUES(?,?,?,?)"), stores)
    cur.executemany(ph("INSERT INTO dim_promo(promo_id,promo_flag,promo_name) VALUES(?,?,?)"), [(1,0,"Regular"),(2,1,"Promotion")])
    start=date.today()-timedelta(days=210)
    date_rows=[]
    for d in range(210):
        dt=start+timedelta(days=d); holiday=int(dt.month in (10,12) and dt.day in (1,25,31))
        date_rows.append((dt,dt.weekday(),dt.strftime("%A"),dt.month,dt.year,holiday))
    cur.executemany(ph("INSERT INTO dim_date(date_value,day_of_week,day_name,month,year,is_holiday) VALUES(?,?,?,?,?,?)"),date_rows)

    rows = []
    row_id = 1
    start = date.today() - timedelta(days=210)
    for d in range(210):
        dt = start + timedelta(days=d)
        dow = dt.weekday()
        holiday = int(dt.month in (10, 12) and dt.day in (1, 25, 31))
        for store_id, _, _, _ in stores:
            weather = 26 + 4 * math.sin(d / 18) + random.gauss(0, 1.5)
            for idx, (sku, _, _, cluster, cost, base_price) in enumerate(products):
                promo = int(((d + idx + store_id) % 17 == 0) or (dow >= 5 and idx % 5 == 0))
                competitor = base_price * (0.96 + 0.08 * random.random())
                price = base_price * (0.96 if promo else 1.0) * (0.98 + 0.04 * random.random())
                season = 1 + 0.18 * math.sin(d / 25 + idx / 4) + (0.10 if dow >= 5 else 0)
                trend = 1 + 0.0012 * d
                elasticity = -1.2 + 0.15 * ((cluster + idx) % 4 - 1)
                base_units = (120 + idx * 6 + store_id * 10) * (1 + 0.05 * cluster)
                demand = base_units * season * trend * (1.18 if promo else 1.0) * (price / base_price) ** elasticity
                units = max(1, round(demand + random.gauss(0, 5)))
                inventory = max(units * 3 + random.randint(0, 90), 40)
                rows.append(
                    (
                        row_id, dt, store_id, sku, units, round(price, 2), cost, promo,
                        holiday, round(weather, 2), max(0, round(random.gauss(4, 3), 2)),
                        round(competitor, 2), inventory,
                    )
                )
                row_id += 1
    cur.executemany(
        ph("INSERT INTO fact_sales(id,sale_date,store_id,sku,units_sold,price,cost,promo,holiday,temp,precipitation,competitor_price,inventory) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)"),
        rows,
    )

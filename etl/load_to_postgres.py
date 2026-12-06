import argparse
import csv
import os
import sqlite3
from datetime import datetime
from pathlib import Path


def conn():
    url=os.getenv('DATABASE_URL','sqlite:///../data/retail_demo.db')
    if url.startswith('sqlite:///'):
        p=Path(url[10:])
        if not p.is_absolute(): p=(Path(__file__).resolve().parent/p).resolve()
        p.parent.mkdir(parents=True,exist_ok=True)
        c=sqlite3.connect(p); c.row_factory=sqlite3.Row; return c
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(url,row_factory=dict_row)


def ph(sql,url):
    return sql if url.startswith('sqlite:///') else sql.replace('?','%s')


def ensure_schema(cur,url):
    schema=(Path(__file__).resolve().parent/'schema.sql').read_text()
    if url.startswith('sqlite:///'):
        cur.executescript(schema)
    else:
        for statement in [x.strip() for x in schema.split(';') if x.strip()]: cur.execute(statement)


def load_normalized(path,url,c,cur):
    cur.execute(ph('DELETE FROM fact_sales',url)); cur.execute(ph('DELETE FROM dim_product',url)); cur.execute(ph('DELETE FROM dim_store',url))
    prod={}; stores={}; rows=[]
    with open(path,newline='') as f:
        for r in csv.DictReader(f):
            sku=r['sku']; sid=int(r['store_id'])
            price=float(r['price']); cost=float(r['cost'])
            prod.setdefault(sku,(sku,f'Product {sku}',r.get('category','General'),int(r.get('cluster',1)),cost,price))
            stores.setdefault(sid,(sid,f'Store {sid}',r.get('city','Bengaluru'),r.get('region','South')))
            rows.append((r['date'],sid,sku,float(r['units_sold']),price,cost,int(r.get('promo',0)),int(r.get('holiday',0)),float(r.get('temp',26)),float(r.get('precipitation',0)),float(r.get('competitor_price',price)),float(r.get('inventory',0))))
    cur.executemany(ph('INSERT INTO dim_product(sku,name,category,cluster,base_cost,list_price) VALUES(?,?,?,?,?,?)',url),list(prod.values()))
    cur.executemany(ph('INSERT INTO dim_store(store_id,name,city,region) VALUES(?,?,?,?)',url),list(stores.values()))
    cur.executemany(ph('INSERT INTO dim_promo(promo_id,promo_flag,promo_name) VALUES(?,?,?)',url),[(1,0,'Regular'),(2,1,'Promotion')])
    dates=sorted({r[0] for r in rows})
    date_rows=[]
    from datetime import date as _date
    for raw_date in dates:
        dt=_date.fromisoformat(raw_date) if isinstance(raw_date,str) else raw_date
        holiday=1 if dt.month in (10,12) and dt.day in (1,25,31) else 0
        date_rows.append((dt,dt.weekday(),dt.strftime('%A'),dt.month,dt.year,holiday))
    cur.executemany(ph('INSERT INTO dim_date(date_value,day_of_week,day_name,month,year,is_holiday) VALUES(?,?,?,?,?,?)',url),date_rows)
    ids=[(i,*r) for i,r in enumerate(rows,1)]
    cur.executemany(ph('INSERT INTO fact_sales(id,sale_date,store_id,sku,units_sold,price,cost,promo,holiday,temp,precipitation,competitor_price,inventory) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',url),ids)
    c.commit(); print(f'Loaded {len(rows)} normalized rows from {path}')


def load_rossmann(path,url,c,cur):
    """Map the Rossmann store-day dataset to the normalized schema.
    Rossmann has no SKU, price, cost, competitor, weather, or inventory columns, so those fields
    are explicitly synthesized for the prototype and should be labeled synthetic in reporting.
    """
    import math, random
    random.seed(42)
    cur.execute(ph('DELETE FROM fact_sales',url)); cur.execute(ph('DELETE FROM dim_product',url)); cur.execute(ph('DELETE FROM dim_store',url))
    rows=[]; products={}; stores={}
    with open(path,newline='') as f:
        for r in csv.DictReader(f):
            sid=int(r['Store']); d=datetime.strptime(r['Date'],'%Y-%m-%d').date()
            sales=float(r.get('Sales') or 0); promo=int(r.get('Promo') or 0); open_flag=int(r.get('Open') or 0)
            units=sales if open_flag else 0.0
            sku=f'ROSS-SKU-{sid:04d}'
            cluster=(sid-1)%3+1
            base_price=80+sid%30+cluster*5
            price=base_price*(0.96 if promo else 1.0)
            cost=base_price*0.58
            holiday=int(str(r.get('StateHoliday','0')) not in ('0',''))
            school=int(r.get('SchoolHoliday') or 0)
            day_index=d.toordinal()
            temp=27+3*math.sin(day_index/30)+random.gauss(0,1)
            comp=price*(0.97+0.06*random.random())
            inventory=max(units*3+30+school*10,40)
            products.setdefault(sku,(sku,f'Rossmann Store {sid} Product','General',cluster,cost,base_price))
            stores.setdefault(sid,(sid,f'Rossmann Store {sid}','Unknown','Imported'))
            rows.append((d,sid,sku,units,round(price,2),round(cost,2),promo,holiday,round(temp,2),0.0,round(comp,2),round(inventory,2)))
    cur.executemany(ph('INSERT INTO dim_product(sku,name,category,cluster,base_cost,list_price) VALUES(?,?,?,?,?,?)',url),list(products.values()))
    cur.executemany(ph('INSERT INTO dim_store(store_id,name,city,region) VALUES(?,?,?,?)',url),list(stores.values()))
    cur.executemany(ph('INSERT INTO dim_promo(promo_id,promo_flag,promo_name) VALUES(?,?,?)',url),[(1,0,'Regular'),(2,1,'Promotion')])
    dates=sorted({r[0] for r in rows})
    date_rows=[(dt,dt.weekday(),dt.strftime('%A'),dt.month,dt.year,int(dt.month in (10,12) and dt.day in (1,25,31))) for dt in dates]
    cur.executemany(ph('INSERT INTO dim_date(date_value,day_of_week,day_name,month,year,is_holiday) VALUES(?,?,?,?,?,?)',url),date_rows)
    ids=[(i,*r) for i,r in enumerate(rows,1)]
    cur.executemany(ph('INSERT INTO fact_sales(id,sale_date,store_id,sku,units_sold,price,cost,promo,holiday,temp,precipitation,competitor_price,inventory) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',url),ids)
    c.commit(); print(f'Loaded {len(rows)} Rossmann rows from {path}; missing pricing/weather/inventory signals are synthetic.')


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--file',default=str(Path(__file__).resolve().parents[1]/'data'/'demo_sales.csv'))
    ap.add_argument('--source',choices=['normalized','rossmann'],default='normalized')
    a=ap.parse_args()
    url=os.getenv('DATABASE_URL','sqlite:///../data/retail_demo.db')
    c=conn(); cur=c.cursor()
    try:
        ensure_schema(cur,url)
        if a.source=='rossmann':
            load_rossmann(a.file,url,c,cur)
        else:
            load_normalized(a.file,url,c,cur)
    finally:
        c.close()

if __name__=='__main__': main()

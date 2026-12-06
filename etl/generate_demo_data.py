from pathlib import Path
from datetime import date,timedelta
import csv,math,random
OUT=Path(__file__).resolve().parents[1]/'data'/'demo_sales.csv'; OUT.parent.mkdir(parents=True,exist_ok=True)
random.seed(42); products=[]
for i in range(1,19):
    cluster=(i-1)%3+1; price=round(40+(i*7)%80+cluster*8,2); cost=round(price*(.52+.03*((i-1)%4)),2)
    products.append((f'SKU-{i:03d}',cluster,price,cost))
rows=[]; start=date.today()-timedelta(days=210)
for d in range(210):
    dt=start+timedelta(days=d); dow=dt.weekday(); holiday=1 if dt.month in (10,12) and dt.day in (1,25,31) else 0
    for sid in (1,2,3):
        temp=26+4*math.sin(d/18)+random.gauss(0,1.5)
        for idx,(sku,cluster,base,cost) in enumerate(products):
            promo=int(((d+idx+sid)%17==0) or (dow>=5 and idx%5==0)); comp=base*(.96+.08*random.random()); price=base*(.96 if promo else 1)*(0.98+.04*random.random())
            season=1+.18*math.sin(d/25+idx/4)+(.10 if dow>=5 else 0); trend=1+.0012*d; e=-1.2+.15*((cluster+idx)%4-1); units=max(1,round((120+idx*6+sid*10)*(1+.05*cluster)*season*trend*(1.18 if promo else 1)*(price/base)**e+random.gauss(0,5)))
            inventory=max(units*3+random.randint(0,90),40)
            rows.append([dt.isoformat(),sid,sku,units,round(price,2),cost,promo,holiday,round(temp,2),round(max(0,random.gauss(4,3)),2),round(comp,2),inventory])
with OUT.open('w',newline='') as f:
    w=csv.writer(f); w.writerow(['date','store_id','sku','units_sold','price','cost','promo','holiday','temp','precipitation','competitor_price','inventory']); w.writerows(rows)
print(OUT)

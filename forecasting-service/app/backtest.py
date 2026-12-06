import argparse
import numpy as np
import pandas as pd

try:
    from .db import query
    from .model import forecast_series
except ImportError:
    from db import query
    from model import forecast_series

def wape(actual,pred):
    return np.sum(np.abs(actual-pred))/max(np.sum(np.abs(actual)),1e-9)*100

def run():
    ap=argparse.ArgumentParser()
    ap.add_argument('--sku',required=True)
    ap.add_argument('--store',type=int,required=True)
    args=ap.parse_args()
    rows=query("SELECT sale_date,units_sold,price,promo,holiday,temp,competitor_price FROM fact_sales WHERE sku=? AND store_id=? ORDER BY sale_date",(args.sku,args.store))
    if not rows: raise SystemExit('No series found')
    df=pd.DataFrame([dict(r) for r in rows])
    cutoff=max(60,len(df)-28)
    train=df.iloc[:cutoff]
    test=df.iloc[cutoff:cutoff+14]
    # forecast_series returns 5 values: (p10, p50, p90, baseline_name, explainability)
    _,p50,_,_,_=forecast_series(train,len(test))
    a=test.units_sold.to_numpy(float); p=np.array(p50)
    mape=np.mean(np.abs((a-p)/np.maximum(a,1)))*100
    print({"sku":args.sku,"store_id":args.store,"MAPE_%":round(float(mape),2),"WAPE_%":round(float(wape(a,p)),2),"n_test":len(a)})

if __name__=='__main__': run()

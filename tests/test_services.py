import os,sys,importlib.util
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/'data'/'retail_demo.db'
os.environ['DATABASE_URL']=f'sqlite:///{DB}'

# Forecasting model unit check
spec=importlib.util.spec_from_file_location('fmodel',ROOT/'forecasting-service/app/model.py')
fmodel=importlib.util.module_from_spec(spec); spec.loader.exec_module(fmodel)
import pandas as pd
rows=[]
for i in range(90): rows.append({'sale_date':f'2026-07-{i%28+1:02d}' if i<28 else pd.Timestamp('2026-07-01')+pd.Timedelta(days=i),'units_sold':100+i%7,'price':100,'promo':0,'holiday':0,'temp':28,'competitor_price':100})
df=pd.DataFrame(rows); p10,p50,p90,baseline,explain=fmodel.forecast_series(df,7)
assert len(p50)==7 and all(p10<=p50) and all(p50<=p90)

spec=importlib.util.spec_from_file_location('pmodel',ROOT/'pricing-service/app/model.py')
pmodel=importlib.util.module_from_spec(spec); spec.loader.exec_module(pmodel)
opt_res = pmodel.optimize(100,60,120,-1.2,'revenue',90,110,500)
assert opt_res[0] >= 90
print('forecast interval test: PASS')
print('pricing optimizer test: PASS')

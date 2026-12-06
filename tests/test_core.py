import os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/'data'/'retail_demo.db'
if DB.exists(): DB.unlink()
os.environ['DATABASE_URL']=f'sqlite:///{DB}'
sys.path.insert(0,str(ROOT/'backend-gateway'))
from app.db import init_db, execute, placeholder
init_db()
assert DB.exists()
rows=execute('SELECT COUNT(*) FROM fact_sales',(),True)
assert rows[0][0] > 10000, rows[0][0]
rows=execute(placeholder('SELECT COUNT(*) FROM dim_product'),(),True)
assert rows[0][0] == 18, rows[0][0]
rows=execute(placeholder('SELECT COUNT(*) FROM dim_store'),(),True)
assert rows[0][0] == 3, rows[0][0]
print('database seed test: PASS')

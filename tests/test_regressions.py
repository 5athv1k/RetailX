import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ['DATABASE_URL'] = f"sqlite:///{(ROOT / 'data' / 'regression.sqlite').resolve()}"
sys.path.insert(0, str(ROOT / 'backend-gateway'))

from app.db import scalar  # noqa: E402

assert scalar([{'count_value': 7}], 'count_value') == 7
assert scalar([{'cluster': 2}], 'cluster') == 2
print('dict-row scalar regression: PASS')

"""Forecasting service demand model adapter.
Imports the unified canonical model specification from shared.forecast_model.
Ensures exact parity of model class, features, and hyperparameters with the backtest.
"""

import sys
from pathlib import Path

# Add shared package to sys.path if not already present
for p in [Path(__file__).resolve().parents[2], Path("/app"), Path(".")]:
    if (p / "shared").exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

from shared.forecast_model import (
    FEATURES,
    FEATURE_LABELS,
    FORECAST_MODEL_CONFIG,
    get_model_config,
    create_forecasting_model,
    make_features,
    seasonal_baseline,
    compute_explainability,
    forecast_series
)
from shared.model_store import load_or_train  # persisted joblib artifacts

def fit_xgb(train):
    """Instantiate and fit the unified forecasting model."""
    model = create_forecasting_model()
    model.fit(train[FEATURES], train["units_sold"])
    return model

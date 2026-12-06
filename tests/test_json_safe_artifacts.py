"""FIX 8: artifacts must serialize to strict JSON — NaN/Infinity become null.

Regression guard for the M5 upload aftermath: ``elasticity.json`` carried 28
bare ``NaN`` tokens (rank-deficient SEs) and ``backtest_report.json`` carried
``'+inf%'`` lift strings. Every strict consumer then crashed:

  * ``GET /elasticity`` and ``GET /evaluation/scorecard`` returned 500 on the
    bare ``NaN`` tokens;
  * ``GET /kpis`` returned 500 because ``_parse_lift('+inf%')`` re-parses to
    ``inf`` and FastAPI's response renderer raises
    ``ValueError: Out of range float values are not JSON compliant``;
  * the product-detail page spun forever on the resulting 500.

``run_mining.json_safe`` is the single choke point: all five artifact
``json.dump`` call sites route through it, and this module proves both the
helper and that the wiring stays wired.
"""

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(ROOT / 'data' / 'regression.sqlite').resolve()}")
sys.path.insert(0, str(ROOT / "backend-gateway"))

from app.mining.run_mining import json_safe  # noqa: E402

RUN_MINING_PY = ROOT / "backend-gateway" / "app" / "mining" / "run_mining.py"


def test_nan_and_infinity_floats_become_null():
    assert json_safe(float("nan")) is None
    assert json_safe(float("inf")) is None
    assert json_safe(float("-inf")) is None


def test_finite_floats_survive_untouched():
    # The extreme-but-finite M5 betas (FIX 9's problem, not ours) must pass
    # through byte-identical — json_safe only removes non-finite values.
    for v in (-100190064.1519, 90956462.0655, -1.0, 0.0, 0.123456789):
        assert json_safe(v) == v


def test_inf_and_nan_percent_strings_become_null():
    # '+inf%' is how the backtest formats an unmeasurable lift; it survives
    # json.dump as a string and re-parses to inf in /kpis._parse_lift.
    for s in ("+inf%", "-inf%", "inf", "Infinity", "-inf", "nan", "NaN%", "  +INFINITY%  "):
        assert json_safe(s) is None, s


def test_ordinary_strings_pass_through():
    # Adversarial: nothing that merely *contains* inf/nan may be nulled,
    # and ordinary percent strings must survive.
    for s in ("infrastructure", "confidence", "nanette", "+5.0%", "-12%", "N/A", ""):
        assert json_safe(s) == s, s


def test_nested_structures_are_cleaned_recursively():
    dirty = {
        "beta": -100190064.1519,
        "std_error": float("nan"),
        "p_value": float("nan"),
        "lift": "+inf%",
        "folds": [{"wape": float("nan"), "mape": 82.6}, [1.0, float("inf")]],
        "clusters": {"3": {"std_error": None, "beta": 1.5}},
    }
    clean = json_safe(dirty)
    assert clean["beta"] == -100190064.1519
    assert clean["std_error"] is None
    assert clean["p_value"] is None
    assert clean["lift"] is None
    assert clean["folds"] == [{"wape": None, "mape": 82.6}, [1.0, None]]
    assert clean["clusters"]["3"] == {"std_error": None, "beta": 1.5}
    # The strict serializer FastAPI uses must accept the result.
    json.dumps(clean, allow_nan=False)


def test_no_bare_nan_or_inf_tokens_survive_serialization():
    dirty = {"a": float("nan"), "b": [float("inf"), {"c": "-inf%"}]}
    text = json.dumps(json_safe(dirty), allow_nan=False)
    assert "NaN" not in text
    assert "Infinity" not in text
    assert "inf" not in text
    assert json.loads(text) == {"a": None, "b": [None, {"c": None}]}


def test_every_artifact_dump_routes_through_json_safe():
    # run_mining writes exactly five JSON artifacts; a future call site that
    # bypasses json_safe would reintroduce the 500s silently.
    source = RUN_MINING_PY.read_text()
    dumps = re.findall(r"json\.dump\(([^,]+),", source)
    assert len(dumps) == 5, f"expected 5 json.dump call sites, found {len(dumps)}: {dumps}"
    for arg in dumps:
        assert "json_safe(" in arg, f"json.dump({arg}, ...) bypasses json_safe"

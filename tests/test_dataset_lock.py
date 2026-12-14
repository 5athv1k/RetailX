"""Dataset operations are serialized: upload vs benchmark restore.

Both `process_company_dataset_upload` and `switch_to_walmart_benchmark`
truncate and retrain everything. When they ran concurrently, both returned
success and the later-finishing upload silently re-activated company after
the switch — the user-visible bug "I cannot shift to the Walmart dataset".
The decorator `_serialized_dataset_op` makes the second operation fail fast
with `DatasetOperationBusy` (surfaced as HTTP 409 by the API).
"""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(ROOT / 'data' / 'regression.sqlite').resolve()}")
sys.path.insert(0, str(ROOT / "backend-gateway"))

import app.dataset_manager as dm  # noqa: E402


def _lock_is_free():
    """True when no dataset operation is running (probe then release)."""
    got = dm._DATASET_OP_LOCK.acquire(blocking=False)
    if got:
        dm._DATASET_OP_LOCK.release()
    return got


def test_upload_and_switch_are_rejected_while_one_is_running():
    assert dm._DATASET_OP_LOCK.acquire(blocking=False), "lock should start free"
    try:
        # Both entry points must fail BEFORE doing any work.
        with pytest.raises(dm.DatasetOperationBusy):
            dm.process_company_dataset_upload(b"not even parsed", "x.csv")
        with pytest.raises(dm.DatasetOperationBusy):
            dm.switch_to_walmart_benchmark()
    finally:
        dm._DATASET_OP_LOCK.release()
    assert _lock_is_free()


def test_lock_released_after_success():
    _serialized = dm._serialized_dataset_op(lambda: "ok")
    assert _serialized() == "ok"
    assert _lock_is_free(), "lock must be released after a successful operation"


def test_lock_released_after_failure():
    def boom():
        raise RuntimeError("processing died mid-way")
    wrapped = dm._serialized_dataset_op(boom)
    with pytest.raises(RuntimeError):
        wrapped()
    assert _lock_is_free(), "lock must be released even when the operation raises"


def test_failed_ingest_keeps_previous_artifacts_and_rolls_back(tmp_path, monkeypatch):
    from unittest.mock import Mock

    conn = Mock()
    monkeypatch.setattr(dm, "connect", lambda: conn)
    monkeypatch.setattr(dm, "DATA_DIR", tmp_path)
    previous = tmp_path / "mining" / "walmart" / "previous"
    previous.mkdir(parents=True)
    (previous / "backtest_report.json").write_text("previous scorecard")

    with pytest.raises(ValueError, match="invalid row"):
        with dm._dataset_ingest("walmart") as (transaction, staged):
            assert transaction is conn
            (staged / "backtest_report.json").write_text("unpublished scorecard")
            raise ValueError("invalid row")

    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
    assert not staged.exists()
    assert (previous / "backtest_report.json").read_text() == "previous scorecard"

"""pytest bootstrap: keep the suite away from the running demo.

Without this file every test hit ``localhost:8000`` — the live app — so a green
run meant "the demo database is now in whatever state the tests left it".
Approving rows, switching datasets and uploading a company CSV were all
mutating the thing a reviewer would click through afterwards.

By default ``pytest`` now:

1. starts the ``backend-test`` docker service (port 8010), which runs the same
   image against its own database (``retail_test``) and its own ``DATA_DIR``
   (``data_test/``);
2. drops and recreates that database and reloads the Walmart benchmark, so
   every session starts from an identical state;
3. points every test at it via ``BACKEND_URL``.

Point ``BACKEND_URL`` at an instance yourself to opt out:

    BACKEND_URL=http://localhost:8000 pytest tests/ -q     # against the demo

``--collect-only`` skips all of this: collection never talks to a server.
"""

import atexit
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRATCH_URL = "http://localhost:8010"
SCRATCH_DB = "retail_test"


def _log(msg):
    print(f"[conftest] {msg}", file=sys.stderr, flush=True)


def _run(args, timeout=600):
    return subprocess.run(
        args, cwd=REPO, capture_output=True, text=True, timeout=timeout
    )


def _compose(*args, timeout=600):
    return _run(["docker", "compose", *args], timeout=timeout)


def _require_docker():
    if shutil.which("docker") is None:
        raise RuntimeError(
            "docker is not on PATH. Tests need a backend: either install docker, "
            "or aim them at one you already run: BACKEND_URL=http://localhost:8000 pytest"
        )
    probe = _run(["docker", "compose", "version"], timeout=60)
    if probe.returncode != 0:
        raise RuntimeError(
            "docker compose is unavailable:\n"
            f"{probe.stderr.strip()}\n"
            "Install the compose plugin, or run: BACKEND_URL=http://localhost:8000 pytest"
        )


def _wait_healthy(url, timeout=240):
    deadline = time.time() + timeout
    last = "no attempt made"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=3) as resp:
                if resp.status == 200:
                    return
                last = f"HTTP {resp.status}"
        except Exception as exc:  # connection refused while the container boots
            last = str(exc)
        time.sleep(1)
    raise RuntimeError(f"scratch backend never became healthy at {url}: {last}")


def _prepare_scratch_database():
    """Drop and recreate the scratch DB so every session starts identical."""
    user = os.getenv("POSTGRES_USER", "retail")

    # The db service may not be up yet if the stack was never started.
    up = _compose("up", "-d", "db", timeout=300)
    if up.returncode != 0:
        raise RuntimeError(f"could not start the database service:\n{up.stderr}")

    # Wait for readiness first, then run the statements once. Each statement is
    # its own -c: DROP DATABASE cannot run inside a transaction, and psql wraps
    # a multi-statement -c string in one.
    deadline = time.time() + 120
    while True:
        probe = _compose(
            "exec", "-T", "db", "psql", "-U", user, "-d", "postgres", "-c", "SELECT 1;",
            timeout=30,
        )
        if probe.returncode == 0:
            break
        if time.time() > deadline:
            raise RuntimeError(
                "database service never became ready:\n"
                f"{probe.stdout}{probe.stderr}"
            )
        time.sleep(2)

    for statement in (
        f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE);",
        f"CREATE DATABASE {SCRATCH_DB};",
    ):
        res = _compose(
            "exec", "-T", "db", "psql", "-U", user, "-d", "postgres", "-c", statement,
            timeout=60,
        )
        if res.returncode != 0:
            raise RuntimeError(
                f"could not prepare scratch database {SCRATCH_DB}:\n{res.stdout}{res.stderr}"
            )


def _materialise_benchmark_inputs():
    """The scratch backend reads these from DATA_DIR; copy them in verbatim."""
    src, dst = REPO / "data", REPO / "data_test"
    dst.mkdir(exist_ok=True)
    for name in ("walmart_sales.csv", "walmart_normalized_sales.csv"):
        candidate = src / name
        if candidate.exists():
            shutil.copy2(candidate, dst / name)
    mining = src / "mining"
    if mining.is_dir():
        shutil.copytree(mining, dst / "mining", dirs_exist_ok=True, copy_function=shutil.copy2)


def _load_benchmark():
    """Load schema + 100,100 fact rows + baseline queue into the scratch DB.

    Runs the ETL loader directly rather than main() so the mining artifacts we
    just copied in stay untouched (main() would spend ~25s regenerating files
    that are already committed to the repo).
    """
    script = (
        "import sys; sys.path.insert(0, '/app/etl'); "
        "import load_walmart_data as L; "
        "df = L.build_daily_walmart_series('/data_test/walmart_sales.csv'); "
        "conn, url = L.get_connection(); "
        "L.load_into_database(df, conn, url); "
        "conn.close()"
    )
    res = _compose(
        "exec", "-T", "backend-test", "python3", "-c", script, timeout=600
    )
    if res.returncode != 0:
        raise RuntimeError(
            "loading the Walmart benchmark into the scratch database failed:\n"
            f"{res.stdout}\n{res.stderr}"
        )


def _teardown():
    res = _compose("rm", "-sf", "backend-test", "forecasting-test", "pricing-test", timeout=300)
    if res.returncode == 0:
        _log("stopped scratch backend (port 8010)")


def _bootstrap():
    requested = os.environ.get("BACKEND_URL")
    if requested:
        _log(f"using BACKEND_URL={requested} as given (no scratch instance)")
        return
    if any(flag in sys.argv for flag in ("--collect-only", "--co")):
        os.environ["BACKEND_URL"] = SCRATCH_URL  # placeholder; never used
        _log("collection only — skipping scratch backend startup")
        return

    _require_docker()
    _log("preparing isolated test backend (port 8010, database retail_test)")
    # Recreate ALL test-profile containers, not just the backend: a reused
    # forecasting-test/pricing-test would keep serving code from a previous
    # run (no --reload) against a stale retail_test state.
    _compose("stop", "backend-test", "forecasting-test", "pricing-test", timeout=60)
    _compose("rm", "-f", "backend-test", "forecasting-test", "pricing-test", timeout=60)
    _prepare_scratch_database()
    _materialise_benchmark_inputs()
    up = _compose("up", "-d", "backend-test", timeout=600)
    if up.returncode != 0:
        raise RuntimeError(f"could not start backend-test:\n{up.stderr}")
    _wait_healthy(SCRATCH_URL)
    started = time.time()
    _load_benchmark()
    _log(f"scratch backend ready in {time.time() - started:.1f}s (benchmark loaded)")
    os.environ["BACKEND_URL"] = SCRATCH_URL
    atexit.register(_teardown)


_bootstrap()


import pytest  # noqa: E402  (imported after bootstrap so env is set first)


@pytest.fixture(scope="session")
def backend_url():
    """Base URL of the backend under test."""
    return os.environ["BACKEND_URL"]

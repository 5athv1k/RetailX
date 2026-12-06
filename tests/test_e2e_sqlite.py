"""End-to-end smoke test for the three FastAPI services using SQLite.
Run from repository root with: pytest tests/test_e2e_sqlite.py or python tests/test_e2e_sqlite.py
"""
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        return s.getsockname()[1]


def wait_health(port: int, timeout=120):
    url = f"http://127.0.0.1:{port}/health"
    deadline = time.time() + timeout
    with httpx.Client(timeout=3) as client:
        while time.time() < deadline:
            try:
                response = client.get(url)
                if response.status_code == 200 and response.json().get("status") == "ok":
                    return
            except Exception:
                pass
            time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for {url}")


def test_e2e_sqlite():
    DB = Path('/tmp/retailiq_e2e_test.sqlite')
    if DB.exists():
        DB.unlink()
    # Seed with retail demo database
    demo_db = ROOT / "data" / "retail_demo.db"
    if demo_db.exists():
        shutil.copy(demo_db, DB)

    ports = {"backend": free_port(), "forecast": free_port(), "pricing": free_port()}
    env_base = os.environ.copy()
    env_base.update({"DATABASE_URL": f"sqlite:///{DB}", "PYTHONUNBUFFERED": "1"})
    procs = []

    def launch(service: str, port: int, extra=None):
        env = env_base.copy()
        env.update(extra or {})
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT / service,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        procs.append((service, proc))
        return proc

    try:
        launch("forecasting-service", ports["forecast"])
        wait_health(ports["forecast"])
        launch("pricing-service", ports["pricing"], {"FORECAST_SERVICE_URL": f"http://127.0.0.1:{ports['forecast']}"})
        wait_health(ports["pricing"], 60)
        launch("backend-gateway", ports["backend"], {"FORECAST_SERVICE_URL": f"http://127.0.0.1:{ports['forecast']}", "PRICING_SERVICE_URL": f"http://127.0.0.1:{ports['pricing']}"})
        wait_health(ports["backend"], 60)

        with httpx.Client(timeout=90) as client:
            base = f"http://127.0.0.1:{ports['backend']}"

            def request(method, path, **kwargs):
                response = client.request(method, base + path, **kwargs)
                if response.status_code >= 400:
                    raise RuntimeError(f"{method} {path}: {response.status_code} {response.text}")
                return response.json()

            analyst = request("POST", "/auth/login", json={"email": "analyst@retail.ai", "password": "analyst123"})
            headers = {"Authorization": f"Bearer {analyst['access_token']}"}
            assert len(request("GET", "/products?limit=3", headers=headers)) == 3
            assert len(request("GET", "/products/SKU-001/1", headers=headers)["history"]) == 60
            forecast = request("POST", "/forecast", headers=headers, json={"sku": "SKU-001", "store_id": 1, "horizon_days": 7})
            assert len(forecast["forecast"]) == 7
            optimization = request("POST", "/optimize-price", headers=headers, json={"sku": "SKU-001", "store_id": 1, "objective": "margin"})
            assert optimization["min_allowed"] <= optimization["recommended_price"] <= optimization["max_allowed"]
            # SKU-001 has no fitted elasticity entry in this dataset's
            # elasticity.json. The simulator used to fabricate β=-1.00 and
            # answer happily; it now refuses honestly with 422 (FIX M1).
            sim_res = client.post(f"{base}/simulate-price", headers=headers, json={"sku": "SKU-001", "store_id": 1, "price": optimization["recommended_price"]})
            assert sim_res.status_code == 422, f"expected honest 422, got {sim_res.status_code}: {sim_res.text}"
            recommendation = request("POST", "/recommendations", headers=headers, json={"sku": "SKU-001", "store_id": 1, "objective": "revenue"})
            assert recommendation["status"] == "pending"
            manager = request("POST", "/auth/login", json={"email": "manager@retail.ai", "password": "manager123"})
            manager_headers = {"Authorization": f"Bearer {manager['access_token']}"}
            decision = request("POST", f"/recommendations/{recommendation['id']}/decision", headers=manager_headers, json={"decision": "approved"})
            assert decision["status"] == "approved"
            kpis = request("GET", "/kpis", headers=headers)
            assert kpis["pending_price_changes"] == 0 and kpis["sales_rows"] == 11340

        print("FULL SQLITE API E2E: PASS")
    finally:
        diagnostics = []
        for service, proc in reversed(procs):
            proc.terminate()
            try:
                out, _ = proc.communicate(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, _ = proc.communicate(timeout=2)
            bad = [line for line in out.splitlines() if any(tag in line for tag in ("Traceback", "ERROR:", "KeyError", "Internal Server Error", "Exception in ASGI"))]
            if bad:
                diagnostics.extend([f"{service}: {line}" for line in bad[:10]])
        if diagnostics and 'sys' in locals() and sys.exc_info()[0] is not None:
            print("Service diagnostics on failure:")
            print("\n".join(diagnostics))



if __name__ == "__main__":
    test_e2e_sqlite()

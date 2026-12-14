"""Exercise a disposable production-configured stack through its public gateway."""

import argparse
import os

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Frontend origin, such as http://localhost:13000")
    parser.add_argument("--sku", default="WMT-GRO-01")
    parser.add_argument("--store", type=int, default=1)
    parser.add_argument("--verify-id", type=int, help="Verify an existing decision after a restart")
    args = parser.parse_args()

    with httpx.Client(base_url=args.url.rstrip("/") + "/api", timeout=90) as client:
        def request(method, path, *, headers=None, **kwargs):
            response = client.request(method, path, headers=headers, **kwargs)
            if not response.is_success:
                raise RuntimeError(f"{method} {path} returned {response.status_code}: {response.text[:500]}")
            return response.json()

        def login(role):
            account = request("POST", "/auth/login", json={
                "email": os.environ[f"RETAILX_SMOKE_{role}_EMAIL"],
                "password": os.environ[f"RETAILX_SMOKE_{role}_PASSWORD"],
            })
            assert account["user"]["role"] == role.lower()
            return {"Authorization": f"Bearer {account['access_token']}"}

        assert request("GET", "/health")["status"] == "ok"
        manager = login("MANAGER")

        def saved_decision(rec_id):
            rows = request("GET", "/recommendations", headers=manager, params={"status": "history", "rec_id": rec_id})
            assert len(rows) == 1
            saved = rows[0]
            assert saved["status"] == "approved"
            assert saved["decided_at"] and saved["decided_by"] == os.environ["RETAILX_SMOKE_MANAGER_EMAIL"]
            assert saved["sku"] == args.sku and saved["store_id"] == args.store
            assert saved["scenario"]["horizon_days"] == len(saved["scenario"]["forecast_days"]) == 7
            return saved

        if args.verify_id is not None:
            saved_decision(args.verify_id)
            print(f"Recommendation {args.verify_id} survived restart.")
            return

        demo_response = client.post("/auth/login", json={"email": "manager@retail.ai", "password": "manager123"})
        assert demo_response.status_code == 401
        cross_origin = client.options("/forecast", headers={
            "Origin": "https://untrusted.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization",
        })
        assert "access-control-allow-origin" not in cross_origin.headers

        analyst = login("ANALYST")
        assert client.post("/dataset/switch", headers=analyst, json={"source": "walmart"}).status_code == 403
        assert client.post("/dataset/upload", headers=analyst, files={
            "file": ("sample.csv", b"date,sku,store_id,units_sold,price\n", "text/csv")
        }).status_code == 403
        pair = {"sku": args.sku, "store_id": args.store}
        forecast = request("POST", "/forecast", headers=analyst, json={**pair, "horizon_days": 7})["forecast"]
        assert len(forecast) == 7
        optimization = request("POST", "/optimize-price", headers=analyst, json={**pair, "objective": "margin"})
        price = next(candidate for candidate in (optimization["max_allowed"], optimization["min_allowed"])
                     if candidate != optimization["current_price"])
        comparison = request("POST", "/simulate-price", headers=analyst,
                             json={**pair, "price": price, "weekly": True})
        assert comparison["forecast_days"] == forecast
        assert comparison["price"] == price
        assert abs(comparison["base_demand"] - sum(point["p50"] for point in forecast)) < 0.02

        rec = request("POST", "/recommendations", headers=analyst,
                      json={**pair, "scenario_price": price, "objective": "margin"})
        assert rec["status"] == "pending" and rec["recommended_price"] == price
        decision = f"/recommendations/{rec['id']}/decision"
        assert client.post(decision, headers=analyst, json={"decision": "approved"}).status_code == 403
        assert request("POST", decision, headers=manager, json={"decision": "approved"})["status"] == "approved"
        assert client.post(decision, headers=manager, json={"decision": "approved"}).status_code == 409
        assert saved_decision(rec["id"])["scenario"] == comparison
        print(f"Approved recommendation {rec['id']} preserves the seven-day comparison.")


if __name__ == "__main__":
    main()

.PHONY: up down seed mine backtest syntax typecheck build test test-live ci

up:
	docker compose up --build

down:
	docker compose down

seed:
	python3 etl/generate_demo_data.py

mine:
	cd backend-gateway && python3 -m app.mining.run_mining --dataset walmart

backtest:
	cd forecasting-service && DATABASE_URL=sqlite:///../data/retail_demo.db python3 -m app.backtest --sku WMT-GRO-01 --store 1

syntax:
	python3 -m compileall -q backend-gateway forecasting-service pricing-service etl

# ── Quality gates ────────────────────────────────────────────────────────────

# Type-check only. Exits 0 with no output on success.
typecheck:
	cd frontend && npx tsc --noEmit

# Production build; fails the gate on any prerender or compile error.
build:
	cd frontend && npx next build

# Default target: pytest starts its own isolated backend on port 8010 with its
# own database (retail_test) and data dir, reloads the benchmark, then tears it
# down. Nothing here touches the demo on port 8000.
test:
	python3 -m pytest tests/ -q

# Same assertions, deliberately aimed at the running demo. This mutates it.
test-live:
	BACKEND_URL=http://localhost:8000 python3 -m pytest tests/ -q

ci: syntax typecheck build test

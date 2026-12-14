# RetailX production deployment

The production Compose file runs the Next.js frontend, three Python services and PostgreSQL. Browser requests go through the frontend’s same-origin `/api` route. PostgreSQL and all Python services have private container ports. Demo credentials and automatic demo seeding are disabled in production.

## Prepare the host

Use a Docker host with Compose and an HTTPS reverse proxy. Send HTTPS traffic to `127.0.0.1:3000` on the Docker host. Set the proxy’s body-size cap above the app’s 50 MiB upload cap to allow for multipart overhead. Allow enough time for a forecast, dataset switch, or training request to finish. Keep this deployment behind TLS, and limit access to the intended users.

Copy `.env.production.example` to `.env.production` and restrict its filesystem permissions. Fill in unique values for `POSTGRES_PASSWORD` and `JWT_SECRET`. Generate each independently with `openssl rand -hex 32`. The frontend uses a relative public URL, so no server secret belongs in a `NEXT_PUBLIC_*` variable.

Build the images and inspect configuration or image changes before starting the services.

```sh
docker compose --env-file .env.production -f docker-compose.production.yml -p retailx-prod build
```

## First startup

```sh
docker compose --env-file .env.production -f docker-compose.production.yml -p retailx-prod up -d --wait
docker compose --env-file .env.production -f docker-compose.production.yml -p retailx-prod exec backend \
  python -m app.create_user manager@example.com --name "Pricing Manager" --role manager
docker compose --env-file .env.production -f docker-compose.production.yml -p retailx-prod exec backend \
  python -m app.create_user analyst@example.com --name "Retail Analyst" --role analyst
```

Each command prompts for a password. A fresh database starts empty. Managers can upload or switch the shared dataset. Analysts can forecast, compare prices, and submit recommendations. Sign in as manager and use **Full Training** for a new company dataset. Quick Predict reuses a saved model and leaves model evaluation empty for the new upload. To initialize the synthetic benchmark instead, copy its normalized input to the shared production volume first. Switching rebuilds the mining artifacts from that input. Run the following with regular local files available on the Docker host.

```sh
tar -C data -cf - walmart_normalized_sales.csv |
  docker compose --env-file .env.production -f docker-compose.production.yml -p retailx-prod \
    exec -T backend tar -xf - -C /data
```

Then select the synthetic benchmark in the dataset menu. If M5 should be selectable, load `data/m5/m5_foods3_daily.csv` into the same path under `/data`. Dataset switches change the active dataset for the workspace.

Compose creates separate persistent volumes for PostgreSQL and `/data`. Keep backups of both. Each upload or switch publishes a new artifact directory alongside the database change. Keep the artifact revision referenced by each database backup. For a migration of existing RetailX data, restore PostgreSQL and the matching `/data` files together before opening access. Existing seeded demo identities cannot sign in under production configuration.

## Smoke test before opening access

On a fresh smoke-test stack, confirm the frontend loads over HTTPS and that `/api/health` responds. Sign in as analyst, open an SKU’s seven-day forecast, compare a price, and submit it. Sign in separately as manager and approve it. Reopen the same recommendation in History after restarting the backend and PostgreSQL. Use test data and test accounts so the smoke test does not add decisions to a live workspace.

For an API check through the frontend proxy, the test runner needs Python with `httpx`. Supply the disposable accounts via `RETAILX_SMOKE_ANALYST_EMAIL`, `RETAILX_SMOKE_ANALYST_PASSWORD`, `RETAILX_SMOKE_MANAGER_EMAIL`, and `RETAILX_SMOKE_MANAGER_PASSWORD`. The script submits and approves one test recommendation. Pass its printed ID with `--verify-id` after restarting to check persistence.

```sh
python tests/production_smoke.py http://localhost:3000
```

## Before using recommendations for live pricing

Run Full Training on representative company data and review forecast error and interval coverage at the horizons you use. The scorecard for a current run carries forward the latest available price, competitor price, promotion, holiday flag, and temperature at each forecast origin. Older scorecards used holdout observations. Re-run those evaluations before relying on the results.

The scorecard evaluates per-series model fits and calibrates intervals on earlier forecast errors. Live forecasts can serve a pooled saved model and use its own interval calculation. Evaluate the served forecasts directly during staging.

If the scorecard has insufficient history, collect additional data or run an evaluation designed for a shorter available horizon. Check validation across the stores and products in the proposed rollout. Simulated lift estimates a counterfactual using fitted price elasticity. Verify business impact with a controlled pilot and keep manager approval in place for price changes.

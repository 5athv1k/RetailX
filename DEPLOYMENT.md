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

Each command prompts for a password. A fresh database starts empty. Sign in as manager and upload approved company data using **Upload**, then use **Full training** to produce fitted artifacts for new SKU data. To initialize the synthetic benchmark instead, copy its inputs to the shared production volume first. Run the following with regular local files available on the Docker host.

```sh
tar -C data -cf - walmart_sales.csv walmart_normalized_sales.csv mining/walmart |
  docker compose --env-file .env.production -f docker-compose.production.yml -p retailx-prod \
    exec -T backend tar -xf - -C /data
```

Then select the synthetic benchmark in the dataset menu. If M5 should be selectable, load `data/m5/m5_foods3_daily.csv` and any compatible artifacts under `data/mining/m5` into the same paths under `/data`. Dataset switches change the active dataset for the workspace.

Compose creates separate persistent volumes for PostgreSQL and `/data`. Keep backups of both. For a migration of existing RetailX data, restore PostgreSQL and the matching `/data` files together before opening access. Existing seeded demo identities cannot sign in under production configuration.

## Smoke test before opening access

On a fresh smoke-test stack, confirm the frontend loads over HTTPS and that `/api/health` responds. Sign in as analyst, open an SKU’s seven-day forecast, compare a price, and submit it. Sign in separately as manager and approve it. Reopen the same recommendation in History after restarting the backend and PostgreSQL. Use test data and test accounts so the smoke test does not add decisions to a live workspace.

For an API check through the frontend proxy, the test runner needs Python with `httpx`. Supply the disposable accounts via `RETAILX_SMOKE_ANALYST_EMAIL`, `RETAILX_SMOKE_ANALYST_PASSWORD`, `RETAILX_SMOKE_MANAGER_EMAIL`, and `RETAILX_SMOKE_MANAGER_PASSWORD`. The script submits and approves one test recommendation. Pass its printed ID with `--verify-id` after restarting to check persistence.

```sh
python tests/production_smoke.py http://localhost:3000
```

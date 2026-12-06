<div align="center">

# RetailX

**Retail demand forecasting and dynamic pricing**

Forecast the next seven days, compare shelf prices, and send a proposal to a manager with the numbers behind it.

`Next.js` · `FastAPI` · `XGBoost` · `PostgreSQL`

[Run locally](#run-locally) · [Architecture](#architecture) · [Production setup](DEPLOYMENT.md)

</div>

---

## The problem

Retail teams need to decide how much stock to carry and whether a price change makes sense. Past sales alone leave three questions open.

| Decision | What RetailX shows |
|---|---|
| **How much might sell next week?** | A seven-day SKU-and-store forecast with a point estimate and a prediction band. |
| **What happens at a different shelf price?** | Current and proposed prices side by side, with estimated units, revenue, and gross profit for the same period. |
| **Who signed off, and what did they see?** | The saved price comparison, the decision, the reviewer, and the decision timestamp. |

## The workflow

1. **Explore the dashboard and catalog.** Open the featured product from the dashboard or find a SKU and store in the catalog.
2. **Forecast demand.** Review daily expected units and the range of likely outcomes.
3. **Compare shelf prices.** Change the proposed price and see the simulated effect across the next seven days. The pricing engine checks the cost floor and price bounds.
4. **Submit for review.** RetailX saves the proposed price and the comparison that accompanied it.
5. **Record the decision.** A manager reviews the proposal. History keeps the submitted scenario alongside the final status, reviewer, and timestamp.

| Role | Access |
|---|---|
| **Analyst** | Explore sales, run forecasts and price comparisons, and submit recommendations. |
| **Manager** | Review recommendations, approve or reject them, and apply a custom price within the allowed range. |

An approval records a decision in RetailX. Shelf price changes require a separate operational step or point-of-sale integration.

---

## Architecture

```mermaid
flowchart LR
    UI["Next.js dashboard and review queue"] --> API["FastAPI gateway"]
    API --> FC["Forecasting service<br/>XGBoost"]
    API --> PR["Pricing service<br/>Elasticity and price limits"]
    PR --> FC
    API --> DB[("PostgreSQL<br/>Sales, accounts, and decisions")]
    FC --> DB
    PR --> DB
    FC --> DATA[("Persistent data and model files")]
    API --> DATA
```

| Layer | Implementation |
|---|---|
| Interface | Next.js 16, React 19, TypeScript, Tailwind CSS, Recharts, and Lucide. |
| API and sign-in | Python 3.11, FastAPI, Uvicorn, and role-checked JWT authentication. |
| Forecasting and analysis | XGBoost, pandas, NumPy, scikit-learn, and statsmodels. Forecasts use lagged sales, seasonality, and available retail signals. |
| Pricing | Simulations use estimated price elasticity and constraints. Objectives cover revenue, gross profit, and inventory clearance. |
| Storage and runtime | PostgreSQL for application records, persistent model and dataset files, and Docker Compose. SQLite supports isolated tests. |

The browser calls RetailX’s own API. Forecasting and pricing run in the Python services, so there is no external model API key to configure.

---

## Data provenance and limitations

| Dataset | What to know |
|---|---|
| **Synthetic Walmart-style benchmark** | The bundled retail benchmark contains 100,100 generated SKU-day rows across 10 SKUs and 10 stores. SKU-level sales, prices, and inventory are simulated. Historical store and calendar signals inform the generator. |
| **Real M5 Walmart subset** | The repository includes a preparation script. Supply the three original M5 input CSVs separately, then generate the normalized input described below. |
| **Company uploads** | The upload screen accepts the documented CSV or Excel schema. Use full training to fit models for a new dataset. Company data and trained artifacts stay in your workspace. |

Forecast error and interval coverage depend on the dataset and horizon. A backtest on the synthetic benchmark measures performance on that benchmark. Pricing lift is a model estimate and should be interpreted as a simulated outcome. Products with insufficient price variation can lack a fitted response.

<details>
<summary><b>Prepare M5 data</b></summary>

Pass a folder containing `sales_train_validation.csv`, `sell_prices.csv`, and `calendar.csv` to the preparation script. Install the ETL dependencies from `etl/requirements.txt` first.

```sh
python etl/load_m5_data.py --input-dir /path/to/m5
```

The script writes `data/m5/m5_foods3_daily.csv`. In the app, choose **Real M5 Walmart Dataset** or upload an appropriately sized extract for your analysis.

</details>

---

## Run locally

Requires Docker with Compose. From the repository root, run:

```sh
docker compose up -d --build --wait
```

Open [RetailX](http://localhost:3000). Choose **Manager** on the sign-in screen to fill the local demo credentials, sign in, and select the **Synthetic Walmart-style benchmark** in the dataset menu to start with the bundled benchmark. The **Analyst** demo account can then submit a comparison for manager review. Production mode disables demo accounts.

## Verification

| Check | What it covers |
|---|---|
| `make typecheck` and `make build` | TypeScript and the Next.js production build. Run `npm ci` in `frontend/` first. |
| `make test` | Python suite. By default it uses a separate database and dataset directory for integration tests. |
| `tests/production_smoke.py` | Seven-day forecast, price comparison, analyst submission, manager authorization, duplicate-decision handling, and the saved snapshot through the production frontend proxy. |
| Production-configured browser test | The dashboard opened the forecast, an analyst submitted the compared price, and a manager approved it. The decision remained in history after restarting the backend and PostgreSQL. |

The [GitHub Actions CI template](docs/github-actions-ci.yml) can be enabled by placing it at `.github/workflows/ci.yml` with a workflow-authorized credential.

## Production setup

The production Compose configuration uses a same-origin API route, private backend services, persistent storage, and separately provisioned accounts. [DEPLOYMENT.md](DEPLOYMENT.md) covers building the images, setting secrets, initializing data, and running the smoke test on an HTTPS host.

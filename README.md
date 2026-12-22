# EVE Manufactoring Helper

A web app for planning manufacturing in EVE Online. Compare profitability and market demand
across five trade hubs, calculate invention shopping lists, and track personal production
expenses and income from partial sales. Uses public ESI and EVE Ref data; no EVE API keys needed.

## Run

Requires Docker with Docker Compose.

1. Copy `.env.example` to `.env` and configure the database and Redis credentials:

   ```bash
   cp .env.example .env
   ```

   On Windows PowerShell, use `Copy-Item .env.example .env` instead.

2. Build and start the project:

   ```bash
   docker compose up -d --build --wait
   ```

3. Create the first administrator and enter a password of at least 12 characters when prompted:

   ```bash
   docker compose exec api python -m app.domains.accounts.manage --username admin
   ```

4. Open [localhost:8000](http://localhost:8000) and log in. Administrators create additional
   accounts at `/admin`.

Market data loads in the background; initial results may take time to appear.
The port can be changed with `APP_PORT`. Database and cache data persist in Docker volumes.

To rebuild after code changes, run `docker compose up -d --build --wait` again.

## Tools and libraries

- **Backend:** Python 3.12, FastAPI, Uvicorn.
- **Database:** PostgreSQL, SQLAlchemy async, asyncpg, Alembic migrations.
- **Validation and configuration:** Pydantic, pydantic-settings.
- **Dependency injection:** Dishka.
- **Background jobs and cache:** ARQ, Redis.
- **HTTP integrations:** HTTPX for public ESI and EVE Ref APIs.
- **Frontend:** Jinja2 templates, Alpine.js, JavaScript, CSS.
- **Optimization:** SciPy (used by the currently disabled cargo-planning prototype).
- **Testing:** pytest, pytest-asyncio, pytest-cov, respx, fakeredis, aiosqlite,
  testcontainers.
- **Code checks:** Ruff, mypy, djLint, jsbeautifier, cssbeautifier.
- **Deployment:** Docker, Docker Compose.

## Architecture

The application is a modular monolith. Domain modules separate HTTP routes, business services
and repository interfaces. Dishka assembles dependencies; services manage transactions through
Unit of Work. ARQ workers refresh external data in the background, while requests use saved
market snapshots and cached calculations. The frontend uses server-rendered Jinja2 templates
with Alpine.js for interaction.

## Demo

Screenshots use illustrative sample data, including test production records. Prices, profits and
market freshness shown here are examples, not live quotes. Production records belong to the demo
only; no personal account data is included.

### Opportunities

Compare manufacturing candidates, demand, margins, production time, daily volume share and
prices against trading history. Adjust daily profit to your play schedule and compare it with
continuous production. Limit material purchases by sell-order depth and price range.
Margins use total production costs. Copy item names directly from the results.

![Manufacturing opportunities with sample results](docs/screenshots/opportunities-results.png)

<details>
<summary>Filters and calculation settings</summary>

![Expanded opportunity filters, hubs, taxes and production settings](docs/screenshots/opportunities-filters.png)

</details>

### Blueprint calculator

![Blueprint calculation with market settings, materials and profitability](docs/screenshots/blueprint-calculator.png)

<details>
<summary>Invention supplies for the calculated batch</summary>

![Integrated invention shopping with budget, attempts, T1 BPC runs and supplies](docs/screenshots/blueprint-invention.png)

</details>

### Production history

![Sample production batches with planned and actual quantities, expenses and income](docs/screenshots/production-history.png)

<details>
<summary>Batch details, expense preparation and material shopping</summary>

![Production batch details and actions for expenses and shopping lists](docs/screenshots/production-details.png)

</details>

### Interhub trading

![Interhub trading settings and sample opportunities](docs/screenshots/interhub-trading.png)

### Account settings

![Account settings with production defaults, Telegram and password security](docs/screenshots/account-settings.png)

<details>
<summary>Invention skills by category</summary>

Set individual skill levels in **My account > Invention skills**. Physics, engineering,
encryption and subsystem skills have separate tabs. Defaults are level III; saved levels
apply to Opportunities, the calculator and production estimates.

![Dedicated invention skill settings with category tabs and level III defaults](docs/screenshots/invention-skills.png)

</details>

### Scheduled notifications

![Telegram reminder form with pending and sent sample notifications](docs/screenshots/telegram-notifications.png)

API process count is configured with `API_WORKERS` in `.env` (default: `2`).

## Telegram reminders

In **My account**, save your personal bot token and numeric Telegram user ID. Open the bot in
Telegram and press **Start** first. The **Notifications** page schedules a message after a delay
in minutes or hours and lets you cancel pending reminders.

The dedicated notifications worker sends overdue reminders after downtime. Last attempts and
successful sends are persisted. An interrupted send with an unknown delivery outcome is marked
`uncertain` instead of being blindly repeated; check Telegram before scheduling a replacement.

Bot tokens are encrypted in PostgreSQL. Docker automatically persists the encryption key in the
`notification_secrets` volume shared by the API and notifications worker. Back up this volume
alongside PostgreSQL; losing the key makes saved tokens unreadable. An explicit
`TELEGRAM_ENCRYPTION_KEY` can be configured instead. Tokens are never returned by the settings API.

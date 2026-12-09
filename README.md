# E-commerce Customer Churn — Cloud-Native Data Platform

<!-- After pushing to GitHub, replace <you>/<repo> to show the CI status:
[![CI](https://github.com/<you>/<repo>/actions/workflows/ci.yml/badge.svg)](https://github.com/<you>/<repo>/actions/workflows/ci.yml) -->

An end-to-end data platform for customer churn analysis: automated ingestion from three public sources, profiling and data-quality handling, a normalized OLTP schema, a dimensional OLAP star schema in MySQL (local Docker or Google Cloud SQL), an interactive Streamlit dashboard reading the star schema live, and CI/CD with GitHub Actions.

A fresh clone contains only code and documentation: no data, reports or database. Running the pipeline creates them:

data/raw/: the downloaded source files

data/clean/: the cleaned staging files

Docs/profiling/: the ingestion manifest, EDA report and cleaning summary

A clone with all outputs is in the `.zip` file in the Canvas submission.

Link to the repository: https://github.com/AmbaKap/CDNE-churn-platform


> **Presentation video:** located in the top level of the repo.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        K[Kaggle<br/>churn dataset]
        S[Simplemaps<br/>world cities]
        W[World Bank API<br/>income groups]
    end
    subgraph Pipeline["Pipeline container (Python)"]
        I[ingest] --> P[profile / EDA] --> C[clean]
    end
    subgraph Storage
        R[(data/raw<br/>+ Cloud Storage)]
    end
    subgraph MySQL["MySQL 8.0 — Docker or Cloud SQL"]
        O[(churn_oltp<br/>3NF, empty)]
        ST[(churn_staging)]
        DW[(churn_dw<br/>star schema)]
    end
    K & S & W --> I
    I --> R
    R --> P
    C --> ST --> DW
    Pipeline -. creates .-> O
    DW --> BI[Dashboard<br/>BI/app.py]
```

## Option A - local (needs Git and Docker Desktop)

```bash
git clone https://github.com/AmbaKap/CDNE-churn-platform.git
cd CDNE-churn-platform
docker compose -f Docker/docker-compose.yml up --build
```

That one command builds the pipeline image, starts MySQL 8.0, downloads all three datasets, profiles and cleans them, creates the OLTP schema, builds the star schema and runs the validation checks. When the pipeline log shows `Done`, open **http://localhost:8501**. MySQL and the dashboard keep running; you can also connect with MySQL Workbench at `127.0.0.1:3306` (unless you set DB_PORT; user `churn_app`, password `churn-local-password`). Press `Ctrl+C` to stop; the data is kept for next time.

If port 3306 is already in use, a `.env` file is needed for the local option. To change the defaults (database user, port, snapshot date, Kaggle credentials), copy `Docker/.env.example` to `Docker/.env` and set `DB_PORT=3307` or another port:

1. Copy .env.example

Powershell:
```powershell
Copy-Item Docker\.env.example Docker\.env
```
Command Prompt:
```
copy Docker\.env.example Docker\.env
```
Linux/Mac
```
cp Docker/.env.example Docker/.env
```
2. Open Docker\.env, find the line ```# DB_PORT=3306 ...```, and replace it with ```DB_PORT=3307```
Powershell or Command Prompt:
```
notepad Docker\.env
```

Linux/Mac
```
sed -i 's/^# DB_PORT=3306.*/DB_PORT=3307/' Docker/.env        # Linux
sed -i '' 's/^# DB_PORT=3306.*/DB_PORT=3307/' Docker/.env     # Mac
```

3. Rerun ```docker compose -f Docker/docker-compose.yml up --build```

Useful follow-ups:

```bash
# rerun the pipeline (MySQL already running)
docker compose -f Docker/docker-compose.yml run --rm pipeline

# rerun selected steps only
docker compose -f Docker/docker-compose.yml run --rm pipeline python Scripts/run_pipeline.py --steps dml,validate

# start only the dashboard, without rerunning the pipeline (MySQL must be running)
docker compose -f Docker/docker-compose.yml up -d mysql
docker compose -f Docker/docker-compose.yml up --no-deps dashboard

# stop remove container but keep database
docker compose -f Docker/docker-compose.yml down
# stop and remove everything
docker compose -f Docker/docker-compose.yml down -v
```

## Option B — your own Google Cloud SQL instance (also only Git and Docker Desktop)

Everything runs in containers, including the Google Cloud CLI. You need a Google Cloud project with billing enabled (new accounts get free trial credit).

1. Clone the repo
```bash
git clone https://github.com/AmbaKap/CDNE-churn-platform.git
cd CDNE-churn-platform
```
2. Run the setup script. It signs you in to Google Cloud, then creates a Cloud SQL for MySQL instance, a database user and a Cloud Storage bucket in YOUR project, and writes the connection settings to Docker/.env

```bash
docker compose -f Docker/docker-compose.yml run --rm gcloud bash Scripts/gcp/create_cloudsql_instance.sh
```
You will have to sign in to your Google account when this runs. When asked what Google Auth Library can access, click `Select all`.
When asked for your project id, look in your console and search for the id starting with `project- `. Enter the id INCLUDING the `project-`

3. Build container and run pipeline
```bash
docker compose -f Docker/docker-compose.yml run --rm --build pipeline-cloud
```

4. Run
```bash
docker compose -f Docker/docker-compose.yml run --rm --service-ports dashboard-cloud
```
Then open the dashboard against Cloud SQL, then browse to http://localhost:8501
(in Cloud Shell: Web Preview → Change port → 8501)

5. When finished, delete the instance; the script then asks whether to delete the bucket too
```bash
docker compose -f Docker/docker-compose.yml run --rm gcloud bash Scripts/gcp/delete_cloudsql_instance.sh
```

After running the pipeline, you can see the database in Cloud SQL Studio. You can retrieve the generated password by running:

```
grep CLOUD_DB_PASSWORD Docker/.env
```
The credentials you would sign in with are:

Database: churn_dw (for the OLAP database)

User: churn_app

Password: the value from the above command.

To view files created by the pipeline (e.g., ingested data, EDA) click "Open Editor" from the cloud terminal.

Defaults: region `us-central1`, instance `churn-mysql`, tier `db-f1-micro` (shared core: cheapest, for development and testing, not covered by the Cloud SQL SLA). Override with `-e`, for example:

```bash
docker compose -f Docker/docker-compose.yml run --rm -e REGION=europe-west2 -e TIER=db-g1-small gcloud bash Scripts/gcp/create_cloudsql_instance.sh
```

**The instance is billed for as long as it exists, even when idle.** Delete it with step 3 when you're not using it.

The pipeline connects with the Cloud SQL Python Connector (no Auth Proxy or IP allow-listing needed) using your Google credentials.

## What a run does

| Step | What happens | Output |
|---|---|---|
| `ingest` | Downloads the three sources with retries and validation; uploads them to Cloud Storage on cloud runs | `data/raw/`, `Docs/profiling/ingestion_manifest.json` |
| `profile` | Exploratory data analysis of the raw files | `Docs/profiling/eda/eda_report.md` + charts |
| `clean` | Validation, deduplication, type casting, range rules, quality flags | `data/clean/stg_*.csv`, `Docs/profiling/cleaning_summary.md` |
| `oltp` | Creates the **empty** transactional schema `churn_oltp` (no data is loaded) | 15 tables |
| `ddl` | Creates `churn_staging` and the `churn_dw` star schema | Empty tables |
| `stage` | Loads the cleaned CSVs into `churn_staging` | 3 staging tables |
| `dml` | Builds every dimension and the fact table | Star schema |
| `validate` | Eight integrity checks and a churn roll-up | Printed report |

A successful run ends like this (counts from the current data):

```text
[validate]
  [PASS] fact rows = staging rows
  [PASS] every staged city is in dim_geography
  [PASS] dim_customer is unique per customer
  [PASS] churn count preserved
  [PASS] every country has a World Bank income group
  [PASS] OLTP schema churn_oltp has 15 tables
  [PASS] OLTP schema holds no data
  [INFO] cities without population: 0
        region   country customers churn_rate_pct
  ...
           ALL       ALL     50000           28.9
Done in ...s
```

Any failed check stops the run with an error.

## Data sources and ingestion

| Source | How it's fetched | Licence | Required? |
|---|---|---|---|
| [Ecommerce Customer Behavior Dataset](https://www.kaggle.com/datasets/dhairyajeetsingh/ecommerce-customer-behavior-dataset) (Kaggle, 50,000 customers, 25 columns) | Kaggle REST download endpoint | See the dataset page | Yes |
| [Simplemaps Basic World Cities](https://simplemaps.com/data/world-cities) | Download page scraped with BeautifulSoup for the current (versioned) zip link; `robots.txt` checked first | CC BY 4.0 | No: without it, `city_population` is NULL |
| [World Bank API v2](https://datahelpdesk.worldbank.org/knowledgebase/articles/898590-country-api-queries) country metadata | REST API (JSON), current income classification for the 8 countries | World Bank terms of use | Yes |

`Scripts/ingest.py` handles errors explicitly:

- **Retries** with exponential backoff on rate limits and server errors, and timeouts on every request.
- **Validation before replacing anything:** zip integrity, expected columns, minimum row counts, the 8 expected countries and valid income groups.
- **Atomic writes**, so a failed download never leaves a half-written file.
- **Fallback:** if a download fails, the last good file is kept and the run continues; a required source with no file stops the run with a clear message.
- **Governance:** columns whose names indicate personal data are pseudonymised (salted SHA-256) before landing. The current sources contain none.
- **Lineage:** every run writes a "manifest" with each file's source URL, status, row and column counts, file size and timestamp.

**Kaggle access.** The download is tried anonymously first. If Kaggle requires sign-in, create an API token (kaggle.com → Settings → API) and set `KAGGLE_USERNAME` and `KAGGLE_KEY` in `Docker/.env` (or as repository secrets for GitHub Actions). If you already have the files, put them in `data/raw/` and set `INGEST_OFFLINE=1` to skip downloading.

## Data profiling and quality

Each run regenerates the reports in `Docs/profiling/`:

- **`eda/eda_report.md`**: record counts, schema and types, missing values (including churn rate when missing), numeric distributions, plausibility checks, outliers, churn by category, feature association with churn, correlations.
- **`cleaning_summary.md`**: every cleaning step with the rows affected: schema validation, whitespace trimming, domain validation, deduplication, implausible ages, out-of-range percentages, negative purchase counts, storage precision, required columns, plus missing values and outliers kept unchanged.
- **`ingestion_manifest.json`**: what was downloaded and from where.

Missing values are deliberately **not imputed** in the warehouse: imputation belongs in modelling, fitted on training data only. Every adjusted value is marked with a `dq_` flag in `dim_customer`.

## Data model

| | OLTP: `churn_oltp` | OLAP: `churn_dw` |
|---|---|---|
| Purpose | Record business events as they happen | Analyse churn across many dimensions |
| Shape | 3NF, 15 tables, 19 foreign keys, 21 check constraints | Star: 1 fact, 6 dimensions |
| Grain | One row per event (login, cart, order, email, call...) | One row per customer per snapshot |
| Optimised for | Many small inserts and updates, integrity on entry | Large aggregations, roll-ups, slicing |
| Aggregates stored? | No: rates and totals are calculated | Yes: measures and banded attributes ready to slice |
| Data in this project | **None** (the source is already aggregated) | 50,000 customers |
| Diagram | [`Docs/oltp_erd.mermaid`](Docs/oltp_erd.mermaid) | [`Docs/star_schema.mermaid`](Docs/star_schema.mermaid) |

The OLTP schema shows the operational system whose events would produce the churn dataset; its DDL ends with a column-by-column mapping. The star schema is loaded through a separate `churn_staging` schema, so `churn_dw` contains only star objects. `dim_customer` carries Type 2 slowly-changing-dimension columns (`effective_from`, `effective_to`, `is_current`), ready for history once snapshots are appended.

SQL scripts (MySQL 8.0+):

| File | Contents |
|---|---|
| `Scripts/sql/oltp/oltp_ddl_mysql.sql` | OLTP DDL (no DML: the schema stays empty) |
| `Scripts/sql/olap/01_ddl_mysql.sql` | Staging, work and star-schema DDL, ML feature view |
| `Scripts/sql/olap/02_dml_mysql.sql` | Banding, recursive-CTE calendar, dimension and fact loads |
| `Scripts/sql/olap/03_olap_queries_mysql.sql` | Roll-up, cube, slice, dice, pivot, window functions (`RANK`, `NTILE`, running totals), revenue at risk |

### Running the SQL manually (MySQL Workbench)

All object names are schema-qualified, so no default schema needs selecting. With the local MySQL running:

1. Run `Scripts/sql/olap/01_ddl_mysql.sql` (Execute All).
2. Load staging: `docker compose -f Docker/docker-compose.yml run --rm pipeline python Scripts/run_pipeline.py --steps stage` (the `clean` step must have run before).
3. Run `Scripts/sql/olap/02_dml_mysql.sql`. If staging is empty it stops immediately with `Column 'stage_step_must_run_before_dml' cannot be null`.

Running the DDL again empties staging, so repeat step 2 after it.

## Dashboard

`BI/app.py` is a Streamlit app that queries the `churn_dw` star schema live, using the same connection code as the pipeline (`Scripts/db.py`), so it works against local MySQL or Cloud SQL.

Interactive dashboard (Streamlit) wired to the churn_dw star schema.

Connection: the dashboard should read from the same database the pipeline builds, using the settings in Docker/.env:

Local Docker MySQL: host 127.0.0.1, port 3306, user/password DB_USER / DB_PASSWORD
Cloud SQL: INSTANCE_CONNECTION_NAME, CLOUD_DB_USER / CLOUD_DB_PASSWORD
Scripts/db.py already handles both cases (db.connect()), and Scripts/sql/olap/03_olap_queries_mysql.sql contains tested queries a dashboard can use.

- **Filters:** region, country, lifetime-value tier and gender; every number and chart updates.
- **Headline numbers:** customers, churned customers, churn rate (compared with the overall rate) and lifetime value of churned customers.
- **Charts:** churn by engagement tier, RFM (Recency, Frequency, Monetary) segment, age band and tenure; a value-tier × engagement heatmap; churn and cumulative lifetime value lost by lifetime-value decile.
- **Tables:** churn by country, and the highest-risk segments.

The dashboard remembers query results for 5 minutes to stay fast. "Lifetime value lost" is the lifetime value of the customers who churned, not a forecast of future revenue.

# BI

Interactive dashboard (Streamlit) wired to the `churn_dw` star schema.

Connection: the dashboard should read from the same database the pipeline builds,
using the settings in `Docker/.env`.

`Scripts/db.py` already handles local or cloud run cases (`db.connect()`), and
`Scripts/sql/olap/03_olap_queries_mysql.sql` contains tested queries a dashboard can use.

## CI/CD

`.github/workflows/ci.yml` runs on every push and pull request:

1. **lint-and-test:** `ruff` (Python lint for `Scripts/` and `BI/`), `pytest` (unit tests for ingestion, cleaning and the SQL runner, with network calls mocked), `shellcheck` (shell scripts), and `docker compose config` (compose validation).
2. **end-to-end:** the same `docker compose up --build` a user runs, with live ingestion, failing the build if any validation check fails. The profiling reports are attached to the run as an artifact.

If Kaggle refuses anonymous downloads from GitHub's servers, add `KAGGLE_USERNAME` and `KAGGLE_KEY` as repository secrets (Settings → Secrets and variables → Actions).

## Repository layout

```text
project-root/
├── README.md                 # this file
├── References.md             # APA citations for data sources and tools
├── Docs/                     # diagrams, profiling reports, and slide deck
├── Scripts/
│   ├── ingest.py             # automated ingestion (Kaggle, Simplemaps, World Bank)
│   ├── eda.py                # profiling / EDA
│   ├── clean_datasets.py     # cleaning and data-quality rules
│   ├── load_staging.py       # loads cleaned CSVs into churn_staging
│   ├── db.py                 # connections (local MySQL or Cloud SQL), SQL runner
│   ├── run_pipeline.py       # orchestrates all steps
│   ├── sql/oltp/             # OLTP DDL
│   ├── sql/olap/             # OLAP DDL, DML, queries
│   ├── gcp/                  # Cloud SQL / Cloud Storage create and delete scripts
│   └── tests/                # unit tests
├── Docker/                   # Dockerfile, docker-compose.yml, .env.example, requirements
├── .github/workflows/        # CI pipeline
├── BI/                       # Streamlit dashboard (`app.py`)
└── data/                     # raw and clean files (generated, git-ignored)
```

## Known limitations
- **One snapshot at a time.** The database is optimized for the cross-sectional nature of the data. However, some considerations were taken to account for the possibility of updates, including SCD type 2 and having a `snapshot_date` which captures when the data was last updated.

- **Simplemaps population figures mix city-only (municipal) and urban-area definitions** the dataset also does not specify when it uses a population figure for only the city or the broader city and surrounding areas. So ciy population figures, particularly for major cities, should be interpereted with caution. This should not affect churn analysis, as the rate of churn was similar across different population sizes (see query 6 of `Scripts/sql/olap/03_olap_queries.sql`) 

See [`References.md`](References.md) for all sources and tools.

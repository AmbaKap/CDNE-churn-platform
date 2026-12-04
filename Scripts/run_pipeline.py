"""
End-to-end pipeline: raw sources -> profiling -> cleaning -> MySQL (OLTP schema + OLAP star).

Steps (all by default, in this order; pick a subset with --steps):
    ingest    download all sources into data/raw/ (+ Cloud Storage when GCS_BUCKET is set)
    profile   EDA / profiling report on the raw files -> Docs/profiling/eda/
    clean     cleaning -> data/clean/stg_*.csv, report -> Docs/profiling/cleaning_summary.md
    oltp      create the EMPTY transactional schema churn_oltp (no data is loaded)
    ddl       create churn_staging and the churn_dw star schema
    stage     load data/clean/*.csv into churn_staging
    dml       build the star schema in churn_dw from staging
    validate  integrity checks and a sample OLAP roll-up

Target database (see Scripts/db.py):
    local Docker / any MySQL   DB_HOST, DB_PORT, DB_USER, DB_PASSWORD
    Cloud SQL                  INSTANCE_CONNECTION_NAME, DB_USER, DB_PASSWORD

Usage
    python Scripts/run_pipeline.py
    python Scripts/run_pipeline.py --steps dml,validate --snapshot-date 2026-03-31
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean_datasets  # noqa: E402
import db  # noqa: E402
import eda  # noqa: E402
import ingest  # noqa: E402
import load_staging  # noqa: E402

REPO_ROOT = db.REPO_ROOT
SQL_DIR = Path(__file__).resolve().parent / "sql"
OLAP_DDL = SQL_DIR / "olap" / "01_ddl_mysql.sql"
OLAP_DML = SQL_DIR / "olap" / "02_dml_mysql.sql"
OLTP_DDL = SQL_DIR / "oltp" / "oltp_ddl_mysql.sql"
OLTP_TABLES = 15
ALL_STEPS = ["ingest", "profile", "clean", "oltp", "ddl", "stage", "dml", "validate"]
DB_STEPS = {"oltp", "ddl", "stage", "dml", "validate"}


def step_validate(conn) -> None:
    checks = {
        "fact rows = staging rows":
            "SELECT (SELECT COUNT(*) FROM churn_dw.fact_customer_churn_snapshot) = "
            "(SELECT COUNT(*) FROM churn_staging.stg_customer)",
        "every staged city is in dim_geography":
            "SELECT COUNT(*) = 0 FROM (SELECT DISTINCT country, city "
            "FROM churn_staging.stg_customer) s "
            "LEFT JOIN churn_dw.dim_geography g USING (country, city) WHERE g.geo_key IS NULL",
        "dim_customer is unique per customer":
            "SELECT COUNT(*) = COUNT(DISTINCT customer_id) FROM churn_dw.dim_customer",
        "churn count preserved":
            "SELECT (SELECT SUM(is_churned) FROM churn_dw.fact_customer_churn_snapshot) = "
            "(SELECT SUM(churned) FROM churn_staging.stg_customer)",
        "every country has a World Bank income group":
            "SELECT COUNT(*) = 0 FROM churn_dw.dim_geography "
            "WHERE wb_income_group IS NULL OR wb_income_group = ''",
        "every country has a World Bank region":
            "SELECT COUNT(*) = 0 FROM churn_dw.dim_geography "
            "WHERE region IS NULL OR region = ''",
    }

    oltp_checks = {
        f"OLTP schema churn_oltp has {OLTP_TABLES} tables":
            "SELECT COUNT(*) = %d FROM information_schema.tables "
            "WHERE table_schema = 'churn_oltp'" % OLTP_TABLES,
        "OLTP schema holds no data":
            "SELECT (SELECT COUNT(*) FROM churn_oltp.customer) = 0 "
            "AND (SELECT COUNT(*) FROM churn_oltp.customer_order) = 0",
    }
    failed = 0
    with conn.cursor() as cur:
        for name, sql in checks.items():
            cur.execute(sql)
            ok = bool(cur.fetchone()[0])
            failed += not ok
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        cur.execute("SELECT COUNT(*) FROM information_schema.schemata "
                    "WHERE schema_name = 'churn_oltp'")
        if cur.fetchone()[0]:
            for name, sql in oltp_checks.items():
                cur.execute(sql)
                ok = bool(cur.fetchone()[0])
                failed += not ok
                print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        else:
            print("  [SKIP] OLTP checks: churn_oltp not created (run the 'oltp' step)")
        cur.execute("SELECT COUNT(*) FROM churn_dw.dim_geography WHERE city_population IS NULL")
        print(f"  [INFO] cities without population: {cur.fetchone()[0]}")
        cur.execute("""
            SELECT COALESCE(g.region, 'ALL') AS region,
                   COALESCE(g.country, IF(GROUPING(g.region) = 1, 'ALL', 'subtotal')) AS country,
                   SUM(f.customer_count) AS customers,
                   ROUND(100 * SUM(f.is_churned) / SUM(f.customer_count), 1) AS churn_rate_pct
            FROM churn_dw.fact_customer_churn_snapshot f
            JOIN churn_dw.dim_geography g ON g.geo_key = f.geo_key
            GROUP BY g.region, g.country WITH ROLLUP""")
        cols = [d[0] for d in cur.description]
        print(pd.DataFrame(cur.fetchall(), columns=cols).to_string(index=False))
    if failed:
        raise RuntimeError(f"{failed} validation check(s) failed")


def main():
    db.load_dotenv()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--steps", default=os.getenv("PIPELINE_STEPS") or ",".join(ALL_STEPS))
    ap.add_argument("--snapshot-date", default=os.getenv("SNAPSHOT_DATE") or "2025-12-13")
    ap.add_argument("--raw-dir", default=str(REPO_ROOT / "data" / "raw"))
    ap.add_argument("--clean-dir", default=str(REPO_ROOT / "data" / "clean"))
    ap.add_argument("--offline", action="store_true",
                    help="ingest: skip downloads and use files already in data/raw/")
    a = ap.parse_args()

    steps = [s.strip() for s in a.steps.split(",") if s.strip()]
    unknown = set(steps) - set(ALL_STEPS)
    if unknown:
        ap.error(f"unknown step(s): {sorted(unknown)}")
    steps = [s for s in ALL_STEPS if s in steps]  # always run in pipeline order
    raw_dir, clean_dir = Path(a.raw_dir), Path(a.clean_dir)
    offline = a.offline or os.getenv("INGEST_OFFLINE", "").lower() in ("1", "true", "yes")
    t0 = time.time()

    if "ingest" in steps:
        print("[ingest]" + (" offline" if offline else ""))
        ingest.run(raw_dir, offline=offline)
    if "profile" in steps:
        print("[profile]")
        report = eda.run(raw_dir, REPO_ROOT / "Docs" / "profiling" / "eda")
        print(f"  wrote {report.relative_to(REPO_ROOT)}")
    if "clean" in steps:
        print("[clean]")
        summary = clean_datasets.run(raw_dir, clean_dir)
        print("  wrote data/clean/stg_*.csv and Docs/profiling/cleaning_summary.md")
        print("  " + next(line for line in summary.splitlines() if line.startswith("Source")))

    if DB_STEPS & set(steps):
        print(f"[connect] target: {db.target()}")
        conn = db.connect()
        try:
            if "oltp" in steps:
                print("[oltp] creating empty schema churn_oltp (no data loaded)")
                db.run_sql_file(conn, OLTP_DDL)
            if "ddl" in steps:
                print("[ddl]")
                db.run_sql_file(conn, OLAP_DDL)
            if "stage" in steps:
                print("[stage]")
                load_staging.load(conn, clean_dir)
            if "dml" in steps:
                print(f"[dml] snapshot date {a.snapshot_date}")
                db.run_sql_file(conn, OLAP_DML,
                                pre=[("SET @snapshot_date = %s", (a.snapshot_date,))])
            if "validate" in steps:
                print("[validate]")
                step_validate(conn)
        finally:
            conn.close()
    print(f"Done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()

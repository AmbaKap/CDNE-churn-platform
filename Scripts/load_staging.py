"""
Load the cleaned CSVs from data/clean/ into the churn_staging tables.

Each table is emptied first, then filled in batches, so the step can be rerun.
Empty CSV fields are loaded as SQL NULL. The tables must already exist
(Scripts/sql/olap/01_ddl_mysql.sql).

Usage
    python Scripts/load_staging.py [--clean-dir data/clean]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db  # noqa: E402

STAGING_SCHEMA = "churn_staging"
STAGING = [  # (table, file in data/clean/)
    ("stg_customer", "stg_customer.csv"),
    ("stg_city_population", "stg_city_population.csv"),
    ("stg_country_ref", "stg_country_ref.csv"),
]
BATCH = 5000


def load(conn, clean_dir: Path) -> dict[str, int]:
    counts = {}
    with conn.cursor() as cur:
        for table, file in STAGING:
            path = clean_dir / file
            if not path.exists():
                raise FileNotFoundError(f"{path} not found - run the 'clean' step first")
            df = pd.read_csv(path, keep_default_na=False, na_values=[""])
            df = df.astype(object).where(df.notna(), None)
            target = f"`{STAGING_SCHEMA}`.`{table}`"
            cols = ", ".join(f"`{c}`" for c in df.columns)
            marks = ", ".join(["%s"] * len(df.columns))
            cur.execute(f"DELETE FROM {target}")
            rows = [tuple(r) for r in df.itertuples(index=False, name=None)]
            for start in range(0, len(rows), BATCH):
                cur.executemany(f"INSERT INTO {target} ({cols}) VALUES ({marks})",
                                rows[start:start + BATCH])
            counts[table] = len(rows)
            print(f"  {STAGING_SCHEMA}.{table:22s} {len(rows):>7,} rows")
    conn.commit()
    return counts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--clean-dir", default=str(db.REPO_ROOT / "data" / "clean"))
    a = ap.parse_args()
    db.load_dotenv()
    conn = db.connect()
    try:
        load(conn, Path(a.clean_dir))
    finally:
        conn.close()


if __name__ == "__main__":
    main()

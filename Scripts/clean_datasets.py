"""
Clean the ingested datasets and write staging CSVs plus a cleaning summary.

Inputs  (data/raw/, written by Scripts/ingest.py)
    ecommerce_customer_churn_dataset.csv   required, Kaggle
    wb_country_income.csv                  required, World Bank API (income classification)
    worldcities.csv                        optional, Simplemaps Basic World Cities (CC BY 4.0)

Outputs (data/clean/)
    stg_customer.csv            -> MySQL table churn_staging.stg_customer
    stg_city_population.csv     -> MySQL table churn_staging.stg_city_population
    stg_country_ref.csv         -> MySQL table churn_staging.stg_country_ref
Reports (Docs/profiling/)
    cleaning_summary.md         human-readable report
    cleaning_summary.json       machine-readable report

Usage
    python Scripts/clean_datasets.py [--raw-dir data/raw] [--clean-dir data/clean]
"""
from __future__ import annotations

import argparse
import json
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
PROFILING_DIR = REPO_ROOT / "Docs" / "profiling"

# --------------------------------------------------------------------------
# Expected source schema and rules
# --------------------------------------------------------------------------
SOURCE_COLUMNS = {
    "Age": "age", "Gender": "gender", "Country": "country", "City": "city",
    "Membership_Years": "membership_years", "Login_Frequency": "login_frequency",
    "Session_Duration_Avg": "session_duration_avg", "Pages_Per_Session": "pages_per_session",
    "Cart_Abandonment_Rate": "cart_abandonment_rate", "Wishlist_Items": "wishlist_items",
    "Total_Purchases": "total_purchases", "Average_Order_Value": "average_order_value",
    "Days_Since_Last_Purchase": "days_since_last_purchase",
    "Discount_Usage_Rate": "discount_usage_rate", "Returns_Rate": "returns_rate",
    "Email_Open_Rate": "email_open_rate", "Customer_Service_Calls": "customer_service_calls",
    "Product_Reviews_Written": "product_reviews_written",
    "Social_Media_Engagement_Score": "social_media_engagement_score",
    "Mobile_App_Usage": "mobile_app_usage", "Payment_Method_Diversity": "payment_method_diversity",
    "Lifetime_Value": "lifetime_value", "Credit_Balance": "credit_balance",
    "Churned": "churned", "Signup_Quarter": "signup_quarter",
}

# column order of MySQL table stg_customer
STG_CUSTOMER_ORDER = [
    "customer_id", "age", "gender", "country", "city", "membership_years", "login_frequency",
    "session_duration_avg", "pages_per_session", "cart_abandonment_rate", "wishlist_items",
    "total_purchases", "average_order_value", "days_since_last_purchase", "discount_usage_rate",
    "returns_rate", "email_open_rate", "customer_service_calls", "product_reviews_written",
    "social_media_engagement_score", "mobile_app_usage", "payment_method_diversity",
    "lifetime_value", "credit_balance", "churned", "signup_quarter",
    "dq_age_flag", "dq_rate_clipped_flag", "dq_purchases_invalid_flag",
]

TEXT_COLS = ["gender", "country", "city", "signup_quarter"]
VALID_GENDER = {"Male", "Female", "Other"}
VALID_QUARTER = {"Q1", "Q2", "Q3", "Q4"}
COUNTRY_ISO2 = {  # used to match cities in Simplemaps
    "USA": "US", "Canada": "CA", "UK": "GB", "France": "FR",
    "Germany": "DE", "Japan": "JP", "Australia": "AU", "India": "IN",
}
COUNTRY_ISO3 = {  # used to match countries in the World Bank API response
    "USA": "USA", "Canada": "CAN", "UK": "GBR", "France": "FRA",
    "Germany": "DEU", "Japan": "JPN", "Australia": "AUS", "India": "IND",
}

VALID_INCOME = {"Low income", "Lower middle income", "Upper middle income", "High income"}
AGE_MIN, AGE_MAX = 13, 100
PERCENT_COLS = ["cart_abandonment_rate", "discount_usage_rate", "returns_rate", "email_open_rate"]
SCORE_0_100_COLS = ["social_media_engagement_score"]
NON_NEGATIVE_COLS = [
    "membership_years", "login_frequency", "session_duration_avg", "pages_per_session",
    "wishlist_items", "average_order_value", "days_since_last_purchase",
    "customer_service_calls", "product_reviews_written", "mobile_app_usage",
    "payment_method_diversity", "lifetime_value", "credit_balance",
]
INTEGER_COLS = ["age", "login_frequency", "wishlist_items", "days_since_last_purchase",
                "customer_service_calls", "product_reviews_written", "payment_method_diversity",
                "churned"]
DECIMAL_SCALE = {  # must match DECIMAL(p,s) in sql/01_ddl_mysql.sql
    "membership_years": 1, "session_duration_avg": 1, "pages_per_session": 1,
    "cart_abandonment_rate": 2, "total_purchases": 1, "average_order_value": 2,
    "discount_usage_rate": 2, "returns_rate": 2, "email_open_rate": 2,
    "social_media_engagement_score": 1, "mobile_app_usage": 1,
    "lifetime_value": 2, "credit_balance": 2,
}
REQUIRED_NOT_NULL = ["gender", "country", "city", "membership_years", "login_frequency",
                     "cart_abandonment_rate", "average_order_value", "lifetime_value",
                     "churned", "signup_quarter"]

CITY_ALIASES = {"Cologne": ["Koln"], "Munich": ["Munchen"], "Bangalore": ["Bengaluru"],
                "Delhi": ["New Delhi"]}


# --------------------------------------------------------------------------
# Churn dataset
# --------------------------------------------------------------------------
def clean_churn(path: Path) -> tuple[pd.DataFrame, dict]:
    rep: dict = {"source_file": path.name, "steps": []}

    def log(step: str, rows_affected: int, action: str, detail: dict | None = None):
        rep["steps"].append({"step": step, "rows_affected": int(rows_affected),
                             "action": action, **({"detail": detail} if detail else {})})

    df = pd.read_csv(path)
    rep["rows_in"], rep["columns_in"] = int(len(df)), int(df.shape[1])

    # 1. schema check
    missing = sorted(set(SOURCE_COLUMNS) - set(df.columns))
    extra = sorted(set(df.columns) - set(SOURCE_COLUMNS))
    if missing:
        raise ValueError(f"Source file is missing expected columns: {missing}")
    df = df[list(SOURCE_COLUMNS)].rename(columns=SOURCE_COLUMNS)
    log("Schema check", 0, "All 25 expected columns present; renamed to snake_case",
        {"unexpected_columns_dropped": extra})

    # 2. trim text
    trimmed = 0
    for c in TEXT_COLS:
        s = df[c].astype("string")
        trimmed += int((s != s.str.strip()).sum())
        df[c] = s.str.strip()
    log("Trim whitespace in text columns", trimmed, "Leading/trailing spaces removed")

    # 3. domain validation (rows that cannot be classified are removed)
    bad = pd.Series(False, index=df.index)
    reasons = {}
    for name, mask in {
        "gender_not_in_domain": ~df["gender"].isin(VALID_GENDER),
        "country_not_supported": ~df["country"].isin(COUNTRY_ISO2),
        "signup_quarter_invalid": ~df["signup_quarter"].isin(VALID_QUARTER),
        "churned_not_0_1": ~df["churned"].isin([0, 1]),
        "city_missing": df["city"].isna() | (df["city"] == ""),
    }.items():
        reasons[name] = int(mask.sum())
        bad |= mask.fillna(True)
    city_countries = df.groupby("city")["country"].nunique()
    ambiguous = city_countries[city_countries > 1].index.tolist()
    reasons["city_in_multiple_countries"] = int(df["city"].isin(ambiguous).sum())
    bad |= df["city"].isin(ambiguous)
    df = df[~bad].copy()
    log("Domain validation", int(bad.sum()), "Rows with invalid categorical values removed", reasons)

    # 4. exact duplicates
    dups = int(df.duplicated().sum())
    df = df.drop_duplicates().reset_index(drop=True)
    log("Exact duplicate rows", dups, "Removed")

    # 5. surrogate natural key (source has no customer ID)
    df.insert(0, "customer_id", [f"C{i:06d}" for i in range(1, len(df) + 1)])
    log("Customer ID", len(df), "Generated C000001..C{:06d} in file order".format(len(df)))

    # 6. age plausibility
    age_bad = df["age"].notna() & ((df["age"] < AGE_MIN) | (df["age"] > AGE_MAX))
    detail = {"below_13": int((df["age"] < AGE_MIN).sum()),
              "above_100": int((df["age"] > AGE_MAX).sum()),
              "already_missing": int(df["age"].isna().sum())}
    df["dq_age_flag"] = (age_bad | df["age"].isna()).astype(int)
    df.loc[age_bad, "age"] = np.nan
    log("Implausible age", int(age_bad.sum()),
        f"Set to NULL outside {AGE_MIN}-{AGE_MAX}; dq_age_flag = 1 for these and missing ages",
        detail)

    # 7. percentages and 0-100 scores
    clipped_any = pd.Series(False, index=df.index)
    detail = {}
    for c in PERCENT_COLS + SCORE_0_100_COLS:
        hi, lo = df[c] > 100, df[c] < 0
        detail[c] = {"above_100": int(hi.sum()), "below_0": int(lo.sum())}
        clipped_any |= hi | lo
        df[c] = df[c].clip(lower=0, upper=100)
    df["dq_rate_clipped_flag"] = clipped_any.astype(int)
    log("Percent / score range 0-100", int(clipped_any.sum()),
        "Clipped to [0, 100]; dq_rate_clipped_flag = 1", detail)

    # 8. total purchases
    neg = df["total_purchases"] < 0
    nonint = df["total_purchases"].notna() & (df["total_purchases"].round(6) % 1 != 0)
    df["dq_purchases_invalid_flag"] = neg.astype(int)
    df.loc[neg, "total_purchases"] = np.nan
    log("Negative total_purchases", int(neg.sum()),
        "Set to NULL; dq_purchases_invalid_flag = 1",
        {"non_integer_values_left_unchanged": int(nonint.sum())})

    # 9. other non-negative measures
    detail = {}
    total = 0
    for c in NON_NEGATIVE_COLS:
        m = df[c] < 0
        if m.any():
            detail[c] = int(m.sum())
            total += int(m.sum())
            df.loc[m, c] = np.nan
    log("Negative values in non-negative measures", total, "Set to NULL", detail or None)

    # 10. storage precision
    changed = {}
    for c, scale in DECIMAL_SCALE.items():
        before = df[c].copy()
        df[c] = df[c].round(scale)
        diff = (before - df[c]).abs() > 10 ** -(scale + 6)
        changed[c] = int(diff.sum())
    log("Round to storage precision", sum(changed.values()),
        "Rounded to the DECIMAL scale of the MySQL column (removes float artefacts)", changed)
    for c in INTEGER_COLS:
        df[c] = df[c].round().astype("Int64")

    # 11. required columns
    nulls = {c: int(df[c].isna().sum()) for c in REQUIRED_NOT_NULL if df[c].isna().any()}
    if nulls:
        raise ValueError(f"NOT NULL columns contain missing values: {nulls}")
    log("Required (NOT NULL) columns", 0, "Verified complete", {"columns": REQUIRED_NOT_NULL})

    # 12. reporting only: missing values and outliers (not changed)
    rep["missing_values_after_cleaning"] = {
        c: int(v) for c, v in df[STG_CUSTOMER_ORDER[1:26]].isna().sum().items() if v > 0}
    outliers = {}
    for c in DECIMAL_SCALE | {k: 0 for k in INTEGER_COLS if k not in ("churned",)}:
        s = df[c].dropna().astype(float)
        q1, q3 = s.quantile([0.25, 0.75])
        n = int(((s < q1 - 3 * (q3 - q1)) | (s > q3 + 3 * (q3 - q1))).sum())
        if n:
            outliers[c] = n
    rep["extreme_outliers_3xIQR_kept"] = outliers
    rep["rows_out"] = int(len(df))
    rep["churn_rate_pct"] = round(float(df["churned"].mean() * 100), 2)
    return df[STG_CUSTOMER_ORDER], rep


# --------------------------------------------------------------------------
# Simplemaps world cities -> population for the 40 source cities
# --------------------------------------------------------------------------
def _norm(name) -> str:
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    return s.strip().casefold()


def clean_city_population(path: Path | None, cities: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    rep: dict = {"source_file": path.name if path else None, "steps": []}
    out = cities[["country", "city"]].drop_duplicates().sort_values(["country", "city"])
    out = out.reset_index(drop=True)

    if path is None or not path.exists():
        out["city_population"] = pd.NA
        out["match_status"] = "source_missing"
        rep["steps"].append({"step": "Source file", "rows_affected": 0,
                             "action": "worldcities.csv not found; city_population left NULL"})
        rep["cities_matched"] = 0
        rep["cities_total"] = int(len(out))
        return out, rep

    sm = pd.read_csv(path)
    rep["rows_in"] = int(len(sm))
    need = {"city", "city_ascii", "iso2", "population"}
    if need - set(sm.columns):
        raise ValueError(f"{path.name} is missing columns {sorted(need - set(sm.columns))}")

    sm = sm[sm["iso2"].isin(COUNTRY_ISO2.values())].copy()
    rep["steps"].append({"step": "Filter to 8 source countries", "rows_affected": int(len(sm)),
                         "action": "Kept rows whose iso2 is one of the source countries"})
    sm["population"] = pd.to_numeric(sm["population"], errors="coerce")
    bad_pop = int((sm["population"].isna() | (sm["population"] <= 0)).sum())
    sm.loc[sm["population"] <= 0, "population"] = np.nan
    rep["steps"].append({"step": "Population validity", "rows_affected": bad_pop,
                         "action": "Non-numeric or non-positive population treated as missing"})
    sm["n_city"], sm["n_ascii"] = sm["city"].map(_norm), sm["city_ascii"].map(_norm)

    pops, status, multi = [], [], 0
    for _, r in out.iterrows():
        names = {_norm(n) for n in [r.city] + CITY_ALIASES.get(r.city, [])}
        cand = sm[(sm["iso2"] == COUNTRY_ISO2[r.country]) &
                  (sm["n_city"].isin(names) | sm["n_ascii"].isin(names))]
        if cand.empty:
            pops.append(pd.NA)
            status.append("unmatched")
            continue
        if len(cand) > 1:
            multi += 1
        best = cand.sort_values("population", ascending=False, na_position="last").iloc[0]
        if pd.isna(best["population"]):
            pops.append(pd.NA)
            status.append("matched_no_population")
        else:
            pops.append(int(best["population"]))
            status.append("matched")
    out["city_population"] = pd.array(pops, dtype="Int64")
    out["match_status"] = status
    rep["steps"].append({"step": "Match source cities", "rows_affected": int(len(out)),
                         "action": "Matched on country + accent-insensitive city name or alias; "
                                   "kept the most populous candidate",
                         "detail": {"cities_with_multiple_candidates": multi}})
    rep["cities_total"] = int(len(out))
    rep["cities_matched"] = int((out["match_status"] == "matched").sum())
    rep["unmatched_cities"] = out.loc[out["match_status"] != "matched",
                                      ["country", "city"]].to_dict("records")
    return out, rep


# --------------------------------------------------------------------------
# World Bank income classification -> country reference for the 8 countries
# --------------------------------------------------------------------------
def clean_country_reference(path: Path) -> tuple[pd.DataFrame, dict]:
    rep: dict = {"source_file": path.name, "steps": []}
    if not path.exists():
        raise FileNotFoundError(f"{path} not found - run the 'ingest' step first")
    wb = pd.read_csv(path, keep_default_na=False, na_values=[""])
    rep["rows_in"] = int(len(wb))
    need = {"iso3", "income_group", "wb_region"}
    if need - set(wb.columns):
        raise ValueError(f"{path.name} is missing columns {sorted(need - set(wb.columns))}")
    wb["iso3"] = wb["iso3"].astype(str).str.strip().str.upper()
    wb["income_group"] = wb["income_group"].astype(str).str.strip()
    wb["wb_region"] = wb["wb_region"].fillna("").astype(str).str.strip()
    dups = int(wb.duplicated("iso3").sum())
    wb = wb.drop_duplicates("iso3", keep="last")
    rep["steps"].append({"step": "Duplicate countries", "rows_affected": dups,
                         "action": "Kept the last row per ISO3 code"})

    rows, missing, invalid = [], [], []
    for country, iso3 in COUNTRY_ISO3.items():
        match = wb[wb["iso3"] == iso3]
        if match.empty:
            missing.append(country)
            continue
        income, region = match.iloc[0]["income_group"], match.iloc[0]["wb_region"]
        if income not in VALID_INCOME:
            invalid.append(f"{country} income={income!r}")
        if not region:
            invalid.append(f"{country} region missing")
        rows.append({"country": country, "region": region, "wb_income_group": income})

    if missing or invalid:
        raise ValueError(f"World Bank reference incomplete: missing {missing}, invalid {invalid}")
    out = pd.DataFrame(rows).sort_values("country").reset_index(drop=True)
    rep["steps"].append({"step": "Map to source countries", "rows_affected": int(len(out)),
                         "action": "Matched the 8 churn-dataset countries by ISO3; region and "
                         "income group both taken from the World Bank",
                         "detail": out.set_index("country")[["region", "wb_income_group"]]
                         .to_dict(orient="index")})
    rep["countries_total"] = int(len(out))
    if "retrieved_utc" in wb.columns:
        rep["retrieved_utc"] = str(wb["retrieved_utc"].iloc[0])
    return out, rep


# --------------------------------------------------------------------------
# Summary
# --------------------------------------------------------------------------
def write_summary(churn_rep: dict, city_rep: dict, country_rep: dict, out_dir: Path) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "churn_dataset": churn_rep, "city_population": city_rep,
               "country_reference": country_rep}
    (out_dir / "cleaning_summary.json").write_text(json.dumps(summary, indent=2))

    L = ["# Cleaning summary", "", f"Generated (UTC): {summary['generated_utc']}", "",
         "## 1. Churn dataset", "",
         f"Source `{churn_rep['source_file']}`: {churn_rep['rows_in']:,} rows in, "
         f"{churn_rep['rows_out']:,} rows out. Churn rate after cleaning: "
         f"{churn_rep['churn_rate_pct']}%.", "",
         "| # | Step | Rows affected | Action |", "|---|---|---|---|"]
    for i, s in enumerate(churn_rep["steps"], 1):
        L.append(f"| {i} | {s['step']} | {s['rows_affected']:,} | {s['action']} |")
    L += ["", "Step details:", ""]
    for s in churn_rep["steps"]:
        if s.get("detail"):
            L.append(f"- **{s['step']}**: `{json.dumps(s['detail'])}`")
    L += ["", "Missing values kept as NULL (not imputed, so imputation can be fitted on "
              "training data only):", "",
          "| Column | Missing |", "|---|---|"]
    L += [f"| {c} | {n:,} |" for c, n in churn_rep["missing_values_after_cleaning"].items()]
    L += ["", "Extreme outliers (beyond 3 x IQR) reported but kept unchanged:", "",
          "| Column | Rows |", "|---|---|"]
    L += [f"| {c} | {n:,} |" for c, n in churn_rep["extreme_outliers_3xIQR_kept"].items()]
    L += ["", "## 2. City population (Simplemaps)", ""]
    if city_rep["source_file"] is None:
        L.append("Source file not provided: `city_population` will be NULL for all cities.")
    else:
        L.append(f"Source `{city_rep['source_file']}`: {city_rep['rows_in']:,} rows in. "
                 f"Matched {city_rep['cities_matched']} of {city_rep['cities_total']} cities.")
        L += ["", "| # | Step | Rows affected | Action |", "|---|---|---|---|"]
        for i, s in enumerate(city_rep["steps"], 1):
            L.append(f"| {i} | {s['step']} | {s['rows_affected']:,} | {s['action']} |")
        if city_rep.get("unmatched_cities"):
            L += ["", "Cities without population (NULL in dim_geography): " +
                  ", ".join(f"{u['city']} ({u['country']})" for u in city_rep["unmatched_cities"])]
    L += ["", "## 3. Country reference (World Bank income classification)", "",
          f"Source `{country_rep['source_file']}`: {country_rep['rows_in']:,} rows in, "
          f"{country_rep['countries_total']} countries out"
          + (f", retrieved {country_rep['retrieved_utc']} UTC." if country_rep.get("retrieved_utc")
             else "."), "",
          "| # | Step | Rows affected | Action |", "|---|---|---|---|"]
    for i, s in enumerate(country_rep["steps"], 1):
        L.append(f"| {i} | {s['step']} | {s['rows_affected']:,} | {s['action']} |")
    detail = country_rep["steps"][-1].get("detail", {})

    if detail:
        L += ["", "| Country | World Bank region | Income group |", "|---|---|---|"]
        L += [f"| {c} | {v['region']} | {v['wb_income_group']} |" for c, v in detail.items()]
    text = "\n".join(L) + "\n"
    (out_dir / "cleaning_summary.md").write_text(text)
    return text


def run(raw_dir: Path, clean_dir: Path, churn_file: str = "ecommerce_customer_churn_dataset.csv",
        simplemaps_file: str = "worldcities.csv", worldbank_file: str = "wb_country_income.csv",
        summary_dir: Path = PROFILING_DIR) -> str:
    clean_dir.mkdir(parents=True, exist_ok=True)
    churn, churn_rep = clean_churn(raw_dir / churn_file)
    sm_path = raw_dir / simplemaps_file
    cities, city_rep = clean_city_population(sm_path if sm_path.exists() else None, churn)
    countries, country_rep = clean_country_reference(raw_dir / worldbank_file)
    churn.to_csv(clean_dir / "stg_customer.csv", index=False)
    cities.to_csv(clean_dir / "stg_city_population.csv", index=False)
    countries.to_csv(clean_dir / "stg_country_ref.csv", index=False)
    return write_summary(churn_rep, city_rep, country_rep, summary_dir)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--raw-dir", default=str(REPO_ROOT / "data" / "raw"))
    ap.add_argument("--clean-dir", default=str(REPO_ROOT / "data" / "clean"))
    ap.add_argument("--churn-file", default="ecommerce_customer_churn_dataset.csv")
    ap.add_argument("--simplemaps-file", default="worldcities.csv")
    ap.add_argument("--worldbank-file", default="wb_country_income.csv")
    ap.add_argument("--summary-dir", default=str(PROFILING_DIR))
    a = ap.parse_args()
    print(run(Path(a.raw_dir), Path(a.clean_dir), a.churn_file, a.simplemaps_file,
              a.worldbank_file, Path(a.summary_dir)))


if __name__ == "__main__":
    main()

"""
Basic exploratory data analysis (EDA) of the raw input datasets.

Reads   data/raw/ecommerce_customer_churn_dataset.csv   (required)
        data/raw/worldcities.csv                        (optional, Simplemaps)
Writes  Docs/profiling/eda/eda_report.md               (renders on GitHub)
        Docs/profiling/eda/figures/*.png

The analysis runs on the RAW files (before cleaning) so data-quality problems are
visible. Columns are renamed to snake_case to match the database; values are not
changed. No database connection is needed.

Usage
    python Scripts/eda.py [--raw-dir data/raw] [--out-dir Docs/profiling/eda]
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless: works on servers, CI and Cloud Shell
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean_datasets as cd  # noqa: E402  (reuse schema and cleaning rules)

REPO_ROOT = Path(__file__).resolve().parents[1]
TARGET = "churned"
CATEGORICAL = ["gender", "country", "signup_quarter", "city"]
COLORS = {"retained": "#4C72B0", "churned": "#DD8452", "neutral": "#8C8C8C"}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def md_table(df: pd.DataFrame, floatfmt: str = "{:,.2f}") -> str:
    """Render a DataFrame as a GitHub markdown table without extra dependencies."""
    def fmt(v):
        if isinstance(v, (float, np.floating)):
            return "" if pd.isna(v) else floatfmt.format(v)
        if isinstance(v, (int, np.integer)):
            return f"{v:,}"
        return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join(fmt(v) for v in row) + " |")
    return "\n".join(lines)


def save(fig, out: Path, name: str) -> str:
    path = out / "figures" / name
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return f"figures/{name}"


def churn_rate_table(df: pd.DataFrame, col: str) -> pd.DataFrame:
    t = (df.groupby(col, dropna=False)[TARGET]
           .agg(customers="size", churned="sum", churn_rate_pct="mean")
           .reset_index())
    t["churn_rate_pct"] = t["churn_rate_pct"] * 100
    t["share_pct"] = t["customers"] / len(df) * 100
    return t.sort_values("churn_rate_pct", ascending=False)


# --------------------------------------------------------------------------
# churn dataset EDA
# --------------------------------------------------------------------------
def eda_churn(path: Path, out: Path) -> list[str]:
    raw = pd.read_csv(path)
    missing_cols = sorted(set(cd.SOURCE_COLUMNS) - set(raw.columns))
    if missing_cols:
        raise ValueError(f"{path.name} is missing expected columns: {missing_cols}")
    df = raw[list(cd.SOURCE_COLUMNS)].rename(columns=cd.SOURCE_COLUMNS)
    numeric = [c for c in df.select_dtypes("number").columns if c != TARGET]
    R: list[str] = []
    overall = df[TARGET].mean() * 100

    # 1. overview -----------------------------------------------------------
    R += ["## 1. Churn dataset overview", "",
          f"File `{path.name}`: **{len(df):,} rows x {df.shape[1]} columns**, "
          f"{raw.memory_usage(deep=True).sum() / 1e6:.1f} MB in memory. "
          f"Exact duplicate rows: **{int(df.duplicated().sum()):,}**. "
          f"Columns: {len(numeric)} numeric features, {len(CATEGORICAL)} categorical, "
          f"1 target (`{TARGET}`).", ""]
    types = pd.DataFrame({"column": df.columns,
                          "dtype": [str(t) for t in df.dtypes],
                          "distinct_values": [df[c].nunique() for c in df.columns],
                          "example": [df[c].dropna().iloc[0] for c in df.columns]})
    R += [md_table(types), ""]

    # 2. target -------------------------------------------------------------
    counts = df[TARGET].value_counts().sort_index()
    fig, ax = plt.subplots(figsize=(5, 3.5))
    ax.bar(["Retained (0)", "Churned (1)"], counts.values,
           color=[COLORS["retained"], COLORS["churned"]])
    for i, v in enumerate(counts.values):
        ax.text(i, v, f"{v:,}\n({v / len(df):.1%})", ha="center", va="bottom")
    ax.set_ylabel("Customers")
    ax.set_title("Target distribution")
    ax.set_ylim(0, counts.max() * 1.2)
    img = save(fig, out, "target_distribution.png")
    R += ["## 2. Target: churn", "",
          f"Overall churn rate **{overall:.1f}%** ({int(counts.get(1, 0)):,} churned, "
          f"{int(counts.get(0, 0)):,} retained). The classes are imbalanced roughly 7:3, so "
          "accuracy alone is a weak model metric; prefer ROC-AUC, PR-AUC or recall at a "
          "fixed precision.", "", f"![Target distribution]({img})", ""]

    # 3. missing values -----------------------------------------------------
    miss = df.isna().sum()
    miss = miss[miss > 0].sort_values()
    R += ["## 3. Missing values", ""]
    if miss.empty:
        R += ["No missing values.", ""]
    else:
        fig, ax = plt.subplots(figsize=(7, 0.35 * len(miss) + 1))
        ax.barh(miss.index, miss.values / len(df) * 100, color=COLORS["neutral"])
        ax.set_xlabel("% of rows missing")
        ax.set_title("Missing values by column")
        img = save(fig, out, "missing_values.png")
        mt = pd.DataFrame({"column": miss.index[::-1], "missing": miss.values[::-1],
                           "missing_pct": miss.values[::-1] / len(df) * 100})
        churn_if_missing = [df.loc[df[c].isna(), TARGET].mean() * 100 for c in mt["column"]]
        mt["churn_rate_when_missing_pct"] = churn_if_missing
        R += [f"{len(miss)} of {df.shape[1]} columns have missing values; "
              f"{int(df.isna().any(axis=1).sum()):,} rows "
              f"({df.isna().any(axis=1).mean():.1%}) have at least one. If the churn rate when "
              f"a value is missing differs from {overall:.1f}%, missingness itself is "
              "informative and worth a missing-indicator feature.", "",
              f"![Missing values]({img})", "", md_table(mt), ""]

    # 4. numeric summary ------------------------------------------------------
    desc = df[numeric].describe(percentiles=[0.01, 0.25, 0.5, 0.75, 0.99]).T
    desc["skew"] = df[numeric].skew()
    desc = desc.reset_index().rename(columns={"index": "feature"})
    desc = desc[["feature", "count", "mean", "std", "min", "1%", "25%", "50%",
                 "75%", "99%", "max", "skew"]]
    R += ["## 4. Numeric features", "",
          "Summary statistics on the raw values. Large gaps between the 99th percentile "
          "and the maximum, or |skew| > 1, point to outliers or long tails.", "",
          md_table(desc), ""]

    # 5. data quality rules (same rules clean_datasets.py applies) ----------
    rules = []
    age = df["age"]
    rules.append(("age below 13", int((age < cd.AGE_MIN).sum()), "set to NULL"))
    rules.append(("age above 100", int((age > cd.AGE_MAX).sum()), "set to NULL"))
    for c in cd.PERCENT_COLS + cd.SCORE_0_100_COLS:
        rules.append((f"{c} above 100", int((df[c] > 100).sum()), "clipped to 100"))
        rules.append((f"{c} below 0", int((df[c] < 0).sum()), "clipped to 0"))
    rules.append(("total_purchases below 0", int((df["total_purchases"] < 0).sum()),
                  "set to NULL"))
    nonint = df["total_purchases"].dropna()
    rules.append(("total_purchases not a whole number",
                  int((nonint.round(6) % 1 != 0).sum()), "reported only"))
    for c in cd.NON_NEGATIVE_COLS:
        n = int((df[c] < 0).sum())
        if n:
            rules.append((f"{c} below 0", n, "set to NULL"))
    q = pd.DataFrame(rules, columns=["check", "rows", "handling in clean_datasets.py"])
    q = q[q["rows"] > 0]
    R += ["## 5. Data-quality checks", "",
          "Values that break the plausibility rules applied by `Scripts/clean_datasets.py`:", "",
          md_table(q) if len(q) else "All checks passed.", ""]

    # 6. outliers -------------------------------------------------------------
    rows = []
    for c in numeric:
        s = df[c].dropna()
        q1, q3 = s.quantile([0.25, 0.75])
        iqr = q3 - q1
        rows.append((c, int(((s < q1 - 1.5 * iqr) | (s > q3 + 1.5 * iqr)).sum()),
                     int(((s < q1 - 3 * iqr) | (s > q3 + 3 * iqr)).sum())))
    o = pd.DataFrame(rows, columns=["feature", "outliers_1.5xIQR", "extreme_3xIQR"])
    o = o[o["outliers_1.5xIQR"] > 0].sort_values("outliers_1.5xIQR", ascending=False)
    R += ["## 6. Outliers (IQR rule)", "",
          "Counts of values beyond 1.5x and 3x the interquartile range. These are flagged, "
          "not removed; tree-based models are robust to them, linear models may need "
          "capping or a log transform.", "", md_table(o), ""]

    # 7. categorical vs churn -------------------------------------------------
    R += ["## 7. Categorical features vs churn", ""]
    fig, axes = plt.subplots(1, 3, figsize=(13, 3.8))
    for ax, col in zip(axes, ["gender", "signup_quarter", "country"]):
        t = churn_rate_table(df, col).sort_values(col if col != "country" else "churn_rate_pct")
        ax.bar(t[col].astype(str), t["churn_rate_pct"], color=COLORS["churned"])
        ax.axhline(overall, color="black", ls="--", lw=1, label=f"overall {overall:.1f}%")
        ax.set_title(f"Churn rate by {col}")
        ax.set_ylabel("Churn rate %")
        ax.tick_params(axis="x", rotation=45)
        ax.set_ylim(0, max(t["churn_rate_pct"].max() * 1.25, overall * 1.25))
        ax.legend(fontsize=8)
    img = save(fig, out, "churn_by_category.png")
    R += [f"![Churn by category]({img})", ""]
    for col in ["gender", "signup_quarter", "country"]:
        R += [f"**{col}**", "", md_table(churn_rate_table(df, col)), ""]

    city = churn_rate_table(df, "city").merge(
        df[["city", "country"]].drop_duplicates(), on="city").sort_values("churn_rate_pct")
    fig, ax = plt.subplots(figsize=(8, 9))
    ax.barh(city["city"] + " (" + city["country"] + ")", city["churn_rate_pct"],
            color=COLORS["churned"])
    ax.axvline(overall, color="black", ls="--", lw=1)
    ax.set_xlabel("Churn rate %")
    ax.set_title("Churn rate by city (dashed line = overall)")
    img = save(fig, out, "churn_by_city.png")
    spread = city["churn_rate_pct"].max() - city["churn_rate_pct"].min()
    R += [f"**city**: {df['city'].nunique()} cities, churn rate from "
          f"{city['churn_rate_pct'].min():.1f}% to {city['churn_rate_pct'].max():.1f}% "
          f"(spread {spread:.1f} points). Smaller cities have fewer customers, so part of "
          "the spread is sampling noise.", "", f"![Churn by city]({img})", ""]

    # 8. numeric vs churn -----------------------------------------------------
    rows = []
    for c in numeric:
        g0, g1 = df.loc[df[TARGET] == 0, c].dropna(), df.loc[df[TARGET] == 1, c].dropna()
        pooled = np.sqrt((g0.var() + g1.var()) / 2)
        rows.append((c, g0.mean(), g1.mean(), g0.median(), g1.median(),
                     (g1.mean() - g0.mean()) / pooled if pooled else np.nan,
                     df[[c, TARGET]].dropna().corr().iloc[0, 1]))
    assoc = pd.DataFrame(rows, columns=["feature", "mean_retained", "mean_churned",
                                        "median_retained", "median_churned",
                                        "std_mean_diff", "corr_with_churn"])
    assoc = assoc.reindex(assoc["corr_with_churn"].abs().sort_values(ascending=False).index)
    fig, ax = plt.subplots(figsize=(7, 6))
    a = assoc.sort_values("corr_with_churn")
    ax.barh(a["feature"], a["corr_with_churn"],
            color=[COLORS["churned"] if v > 0 else COLORS["retained"] for v in a["corr_with_churn"]])
    ax.axvline(0, color="black", lw=0.8)
    ax.set_xlabel("Correlation with churn (point-biserial)")
    ax.set_title("Numeric features: association with churn")
    img = save(fig, out, "feature_churn_association.png")
    R += ["## 8. Numeric features vs churn", "",
          "Positive correlation = higher values go with more churn. The standardised mean "
          "difference (churned minus retained, in pooled standard deviations) is a "
          "scale-free effect size: about 0.2 is small, 0.5 medium, 0.8 large. These are "
          "one-feature-at-a-time associations, not causal effects.", "",
          f"![Feature association]({img})", "", md_table(assoc), ""]

    # distributions by churn (display clipped to 1st-99th percentile)
    n_cols = 4
    n_rows = int(np.ceil(len(numeric) / n_cols))
    fig, axes = plt.subplots(n_rows, n_cols, figsize=(14, 2.6 * n_rows))
    for ax, c in zip(axes.flat, assoc["feature"]):
        lo, hi = df[c].quantile([0.01, 0.99])
        bins = np.linspace(lo, hi, 30) if hi > lo else 10
        for val, label in [(0, "retained"), (1, "churned")]:
            ax.hist(df.loc[df[TARGET] == val, c].dropna().clip(lo, hi), bins=bins,
                    density=True, alpha=0.55, color=COLORS[label], label=label)
        ax.set_title(c, fontsize=9)
        ax.tick_params(labelsize=7)
    for ax in list(axes.flat)[len(numeric):]:
        ax.axis("off")
    axes.flat[0].legend(fontsize=8)
    img = save(fig, out, "distributions_by_churn.png")
    R += ["Distributions by churn status (density, clipped to the 1st-99th percentile "
          "for display):", "", f"![Distributions]({img})", ""]

    # churn rate by decile for the strongest features
    top = assoc["feature"].head(6).tolist()
    fig, axes = plt.subplots(2, 3, figsize=(13, 6.5))
    for ax, c in zip(axes.flat, top):
        s = df[[c, TARGET]].dropna()
        s["bin"] = pd.qcut(s[c], 10, duplicates="drop")
        g = s.groupby("bin", observed=True).agg(x=(c, "median"), rate=(TARGET, "mean"))
        ax.plot(g["x"], g["rate"] * 100, marker="o", color=COLORS["churned"])
        ax.axhline(overall, color="black", ls="--", lw=1)
        ax.set_title(c, fontsize=10)
        ax.set_xlabel("median value in decile", fontsize=8)
        ax.set_ylabel("churn rate %", fontsize=8)
    img = save(fig, out, "churn_rate_by_decile.png")
    R += ["Churn rate across deciles of the six most associated features. A curved or "
          "U-shaped line means the relationship is non-linear, which a correlation "
          "coefficient understates.", "", f"![Churn by decile]({img})", ""]

    # 9. correlation between features ----------------------------------------
    corr = df[numeric].corr()
    fig, ax = plt.subplots(figsize=(10, 8.5))
    im = ax.imshow(corr, cmap="RdBu_r", vmin=-1, vmax=1)
    ax.set_xticks(range(len(numeric)), numeric, rotation=90, fontsize=7)
    ax.set_yticks(range(len(numeric)), numeric, fontsize=7)
    fig.colorbar(im, ax=ax, shrink=0.8)
    ax.set_title("Correlation between numeric features")
    img = save(fig, out, "correlation_matrix.png")
    pairs = (corr.where(np.triu(np.ones(corr.shape, dtype=bool), k=1)).stack()
                 .rename("corr").reset_index())
    pairs.columns = ["feature_a", "feature_b", "corr"]
    pairs = pairs.reindex(pairs["corr"].abs().sort_values(ascending=False).index).head(10)
    R += ["## 9. Correlation between features", "",
          "Highly correlated feature pairs (|r| > 0.7) carry overlapping information; "
          "consider keeping one of each pair for linear models.", "",
          f"![Correlation matrix]({img})", "", "Ten strongest pairs:", "",
          md_table(pairs), ""]

    # key observations ------------------------------------------------------
    pos = assoc[assoc["corr_with_churn"] > 0].head(3)
    neg = assoc[assoc["corr_with_churn"] < 0].head(3)
    ct = churn_rate_table(df, "country")
    fixed = q["handling in clean_datasets.py"] != "reported only"
    n_fix, n_report = int(q.loc[fixed, "rows"].sum()), int(q.loc[~fixed, "rows"].sum())
    obs = [f"- Overall churn rate is {overall:.1f}%.",
           "- Features most associated with **more** churn: " +
           ", ".join(f"`{r.feature}` (r = {r.corr_with_churn:+.2f})" for r in pos.itertuples()) + ".",
           "- Features most associated with **less** churn: " +
           ", ".join(f"`{r.feature}` (r = {r.corr_with_churn:+.2f})" for r in neg.itertuples()) + ".",
           f"- Churn by country ranges only from {ct['churn_rate_pct'].min():.1f}% "
           f"({ct.iloc[-1]['country']}) to {ct['churn_rate_pct'].max():.1f}% "
           f"({ct.iloc[0]['country']}), so geography alone explains little.",
           f"- {len(miss)} columns have missing values (up to "
           f"{(miss.max() / len(df)):.1%}); {n_fix:,} values break a plausibility rule "
           f"and will be fixed by cleaning, and {n_report:,} more are reported only "
           "(see section 5).",
           f"- Strongest feature pair: `{pairs.iloc[0]['feature_a']}` / "
           f"`{pairs.iloc[0]['feature_b']}` (r = {pairs.iloc[0]['corr']:+.2f})."]
    return ["## Key observations", ""] + obs + [""] + R


# --------------------------------------------------------------------------
# Simplemaps EDA
# --------------------------------------------------------------------------
def eda_worldcities(path: Path, churn_path: Path) -> list[str]:
    R = ["## 10. Simplemaps world cities", ""]
    if not path.exists():
        return R + [f"`{path.name}` not found in `data/raw/`, so this section is skipped. "
                    "Without it, `city_population` is NULL in `dim_geography`.", ""]
    sm = pd.read_csv(path)
    R += [f"File `{path.name}`: **{len(sm):,} rows x {sm.shape[1]} columns**.", ""]
    miss = sm.isna().sum()
    mt = pd.DataFrame({"column": sm.columns, "dtype": [str(t) for t in sm.dtypes],
                       "missing": miss.values, "missing_pct": miss.values / len(sm) * 100})
    R += [md_table(mt), ""]
    if "iso2" in sm and "population" in sm:
        sub = sm[sm["iso2"].isin(cd.COUNTRY_ISO2.values())]
        pop = pd.to_numeric(sub["population"], errors="coerce")
        R += [f"Rows in the 8 source countries: **{len(sub):,}**, of which "
              f"{int(pop.isna().sum()):,} have no population and "
              f"{int((pop <= 0).sum()):,} have a non-positive population.", ""]
        if "city_ascii" in sub:
            dup = sub.groupby(["iso2", "city_ascii"]).size()
            R += [f"City names that appear more than once within the same country: "
                  f"**{int((dup > 1).sum()):,}** (the cleaning step keeps the most populous).", ""]
    try:
        churn = pd.read_csv(churn_path, usecols=["Country", "City"]).rename(columns=str.lower)
        cities, rep = cd.clean_city_population(path, churn)
        matched = cities[cities["match_status"] == "matched"].sort_values(
            "city_population", ascending=False)
        R += [f"Coverage of the {rep['cities_total']} cities in the churn dataset: "
              f"**{rep['cities_matched']} matched** with a population.", ""]
        if len(matched):
            R += [md_table(matched[["country", "city", "city_population"]]), ""]
        if rep.get("unmatched_cities"):
            R += ["Not matched: " + ", ".join(f"{u['city']} ({u['country']})"
                                              for u in rep["unmatched_cities"]), ""]
    except ValueError as exc:
        R += [f"Could not match cities: {exc}", ""]
    return R


# --------------------------------------------------------------------------
def run(raw_dir: Path, out_dir: Path, churn_file: str = "ecommerce_customer_churn_dataset.csv",
        simplemaps_file: str = "worldcities.csv") -> Path:
    churn_path = raw_dir / churn_file
    if not churn_path.exists():
        raise FileNotFoundError(f"{churn_path} not found - run the 'ingest' step first")
    (out_dir / "figures").mkdir(parents=True, exist_ok=True)
    report = ["# Exploratory data analysis", "",
              f"Generated (UTC) {datetime.now(timezone.utc):%Y-%m-%d %H:%M} by `Scripts/eda.py` "
              "on the raw input files, before cleaning.", ""]
    report += eda_churn(churn_path, out_dir)
    report += eda_worldcities(raw_dir / simplemaps_file, churn_path)
    path = out_dir / "eda_report.md"
    path.write_text("\n".join(report) + "\n", encoding="utf-8")
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--raw-dir", default=str(REPO_ROOT / "data" / "raw"))
    ap.add_argument("--out-dir", default=str(REPO_ROOT / "Docs" / "profiling" / "eda"))
    ap.add_argument("--churn-file", default="ecommerce_customer_churn_dataset.csv")
    ap.add_argument("--simplemaps-file", default="worldcities.csv")
    a = ap.parse_args()
    try:
        path = run(Path(a.raw_dir), Path(a.out_dir), a.churn_file, a.simplemaps_file)
    except FileNotFoundError as exc:
        sys.exit(str(exc))
    n_fig = len(list((path.parent / "figures").glob("*.png")))
    print(f"Wrote {path} and {n_fig} figures in {path.parent / 'figures'}")


if __name__ == "__main__":
    main()

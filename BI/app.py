"""
Customer churn dashboard (Streamlit), reading the churn_dw star schema live.

Run with Docker (recommended):
    docker compose -f Docker/docker-compose.yml up --build      then open http://localhost:8501

Run directly (Python 3.10+, packages from Docker/requirements.txt):
    streamlit run BI/app.py

Connection settings are the same as the pipeline's (Scripts/db.py): DB_HOST / DB_PORT /
DB_USER / DB_PASSWORD for MySQL, or INSTANCE_CONNECTION_NAME for Cloud SQL.
"""
from __future__ import annotations

import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Scripts"))
import db  # noqa: E402  (shared connection code)

st.set_page_config(page_title="Customer churn dashboard", page_icon="📉", layout="wide")
db.load_dotenv()

# Fixed display orders for banded attributes (otherwise charts sort alphabetically)
ENGAGEMENT_ORDER = ["Dormant", "Casual", "Engaged", "Champion"]
RFM_ORDER = ["Champions", "Loyal", "Needs Attention", "At Risk", "Hibernating", "Unknown"]
LTV_ORDER = ["Bronze", "Silver", "Gold", "Platinum"]

# Every query starts from the fact table joined to all dimensions it may filter on
BASE_FROM = """
FROM churn_dw.fact_customer_churn_snapshot f
JOIN churn_dw.dim_geography          g ON g.geo_key              = f.geo_key
JOIN churn_dw.dim_customer           c ON c.customer_key         = f.customer_key
JOIN churn_dw.dim_engagement_profile e ON e.engagement_key       = f.engagement_key
JOIN churn_dw.dim_purchase_profile   p ON p.purchase_profile_key = f.purchase_profile_key
JOIN churn_dw.dim_value_tier         v ON v.value_tier_key       = f.value_tier_key
"""
CHURN_RATE = "ROUND(100 * SUM(f.is_churned) / SUM(f.customer_count), 1)"


# --------------------------------------------------------------------------
# Data access
# --------------------------------------------------------------------------
@st.cache_data(ttl=300, show_spinner=False)
def query(sql: str, params: tuple = ()) -> pd.DataFrame:
    """Run a query and return a DataFrame. Results are cached for 5 minutes."""
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            cols = [d[0] for d in cur.description]
            df = pd.DataFrame(cur.fetchall(), columns=cols)
    finally:
        conn.close()
    # MySQL returns SUM/ROUND results as Decimal; charts need plain numbers
    for col in df.columns:
        if df[col].map(lambda v: isinstance(v, Decimal)).any():
            df[col] = df[col].astype(float)
    return df


def where_clause(filters: dict[str, list[str]]) -> tuple[str, tuple]:
    """Build a parameterised WHERE clause from the sidebar selections (empty = all)."""
    parts, params = [], []
    for column, values in filters.items():
        if values:
            parts.append(f"{column} IN ({', '.join(['%s'] * len(values))})")
            params.extend(values)
    return ("WHERE " + " AND ".join(parts)) if parts else "", tuple(params)


def churn_by(dimension: str, where: str, params: tuple) -> pd.DataFrame:
    sql = f"""
        SELECT {dimension} AS category,
               SUM(f.customer_count) AS customers,
               {CHURN_RATE} AS churn_rate_pct
        {BASE_FROM} {where}
        GROUP BY {dimension}"""
    return query(sql, params)


def bar_chart(df: pd.DataFrame, title: str, order: list[str] | None = None,
              overall: float | None = None) -> alt.Chart:
    sort = order if order else "-y"
    bars = alt.Chart(df).mark_bar().encode(
        x=alt.X("category:N", sort=sort, title=None, axis=alt.Axis(labelAngle=-30)),
        y=alt.Y("churn_rate_pct:Q", title="Churn rate %"),
        tooltip=["category", "customers", "churn_rate_pct"],
    ).properties(title=title, height=300)
    if overall is None:
        return bars
    rule = alt.Chart(pd.DataFrame({"y": [overall]})).mark_rule(strokeDash=[4, 4]).encode(y="y:Q")
    return bars + rule


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------
st.title("Customer churn dashboard")

try:
    options = query(f"""
        SELECT DISTINCT g.region, g.country, v.ltv_tier, c.gender {BASE_FROM}""")
except Exception as exc:  # noqa: BLE001 - show any connection problem in the page
    st.error(f"Could not read the churn_dw star schema: {exc}")
    st.info("Start the database and run the pipeline first: "
            "`docker compose -f Docker/docker-compose.yml up --build`")
    st.stop()

if options.empty:
    st.warning("The star schema is empty. Run the pipeline, then reload this page.")
    st.stop()

# Snapshot date for the caption (works whether or not dim_date exists)
try:
    key = int(query("SELECT MAX(snapshot_date_key) AS k "
                    "FROM churn_dw.fact_customer_churn_snapshot")["k"].iloc[0])
    st.caption(f"Data as of {datetime.strptime(str(key), '%Y%m%d'):%d %B %Y} "
               "(snapshot date) · source: Kaggle Ecommerce Customer Behavior Dataset, "
               "World Bank, Simplemaps")
except Exception:  # noqa: BLE001 - caption is optional
    pass

# ---- sidebar filters
st.sidebar.header("Filters")
regions = st.sidebar.multiselect("Region", sorted(options["region"].unique()))
country_pool = options[options["region"].isin(regions)] if regions else options
countries = st.sidebar.multiselect("Country", sorted(country_pool["country"].unique()))
tiers = st.sidebar.multiselect("Lifetime-value tier",
                               [t for t in LTV_ORDER if t in set(options["ltv_tier"])])
genders = st.sidebar.multiselect("Gender", sorted(options["gender"].unique()))
st.sidebar.caption("Leave a filter empty to include everything.")

where, params = where_clause({"g.region": regions, "g.country": countries,
                              "v.ltv_tier": tiers, "c.gender": genders})

# ---- headline numbers
kpi = query(f"""
    SELECT SUM(f.customer_count) AS customers, SUM(f.is_churned) AS churned,
           {CHURN_RATE} AS churn_rate_pct,
           ROUND(SUM(CASE WHEN f.is_churned = 1 THEN f.lifetime_value ELSE 0 END), 0) AS ltv_lost
    {BASE_FROM} {where}""", params)
overall = float(query(f"SELECT {CHURN_RATE} AS r {BASE_FROM}")["r"].iloc[0])

if pd.isna(kpi["customers"].iloc[0]) or kpi["customers"].iloc[0] == 0:
    st.warning("No customers match these filters.")
    st.stop()

k = kpi.iloc[0]
rate = float(k["churn_rate_pct"])
col1, col2, col3, col4 = st.columns(4)
col1.metric("Customers", f"{int(k['customers']):,}")
col2.metric("Churned", f"{int(k['churned']):,}")
col3.metric("Churn rate", f"{rate:.1f}%", delta=f"{rate - overall:+.1f} pts vs all",
            delta_color="inverse")
col4.metric("Lifetime value lost", f"{float(k['ltv_lost']):,.0f}")

# ---- churn by segment
left, right = st.columns(2)
left.altair_chart(bar_chart(churn_by("e.engagement_tier", where, params),
                            "Churn by engagement tier", ENGAGEMENT_ORDER, overall),
                  width="stretch")
right.altair_chart(bar_chart(churn_by("p.rfm_segment", where, params),
                             "Churn by RFM segment", RFM_ORDER, overall),
                   width="stretch")

left, right = st.columns(2)
age = churn_by("c.age_band", where, params)
left.altair_chart(bar_chart(age, "Churn by age band", sorted(age["category"]), overall),
                  width="stretch")
right.altair_chart(bar_chart(churn_by("c.tenure_band", where, params),
                             "Churn by tenure", None, overall), width="stretch")

# ---- value tier x engagement heatmap (the "dice" view)
heat = query(f"""
    SELECT v.ltv_tier, e.engagement_tier, SUM(f.customer_count) AS customers,
           {CHURN_RATE} AS churn_rate_pct
    {BASE_FROM} {where}
    GROUP BY v.ltv_tier, e.engagement_tier""", params)
base = alt.Chart(heat).encode(
    x=alt.X("engagement_tier:N", sort=ENGAGEMENT_ORDER, title="Engagement tier"),
    y=alt.Y("ltv_tier:N", sort=LTV_ORDER[::-1], title="Lifetime-value tier"),
)
heatmap = base.mark_rect().encode(
    color=alt.Color("churn_rate_pct:Q", title="Churn %", scale=alt.Scale(scheme="reds")),
    tooltip=["ltv_tier", "engagement_tier", "customers", "churn_rate_pct"],
) + base.mark_text().encode(text=alt.Text("churn_rate_pct:Q", format=".1f"))
st.altair_chart(heatmap.properties(title="Churn rate: value tier × engagement", height=260),
                width="stretch")

# ---- lifetime-value deciles (window functions)
deciles = query(f"""
    WITH ranked AS (
        SELECT f.lifetime_value, f.is_churned,
               NTILE(10) OVER (ORDER BY f.lifetime_value DESC) AS ltv_decile
        {BASE_FROM} {where + (' AND' if where else 'WHERE')} f.lifetime_value IS NOT NULL
    ), by_decile AS (
        SELECT ltv_decile, ROUND(100 * AVG(is_churned), 1) AS churn_rate_pct,
               SUM(CASE WHEN is_churned = 1 THEN lifetime_value ELSE 0 END) AS ltv_lost
        FROM ranked GROUP BY ltv_decile
    )
    SELECT ltv_decile, churn_rate_pct,
           ROUND(100 * SUM(ltv_lost) OVER (ORDER BY ltv_decile) / SUM(ltv_lost) OVER (), 1)
               AS cumulative_pct_of_ltv_lost
    FROM by_decile ORDER BY ltv_decile""", params)
st.subheader("Where lifetime value is lost")
st.caption("Customers split into ten equal groups by lifetime value (1 = most valuable).")
left, right = st.columns(2)
left.altair_chart(alt.Chart(deciles).mark_bar().encode(
    x=alt.X("ltv_decile:O", title="Lifetime-value decile"),
    y=alt.Y("churn_rate_pct:Q", title="Churn rate %"),
    tooltip=["ltv_decile", "churn_rate_pct"]).properties(title="Churn rate by decile", height=280),
    width="stretch")
right.altair_chart(alt.Chart(deciles).mark_line(point=True).encode(
    x=alt.X("ltv_decile:O", title="Lifetime-value decile"),
    y=alt.Y("cumulative_pct_of_ltv_lost:Q", title="Cumulative % of value lost",
            scale=alt.Scale(domain=[0, 100])),
    tooltip=["ltv_decile", "cumulative_pct_of_ltv_lost"]).properties(
    title="Cumulative share of lifetime value lost", height=280), width="stretch")

# ---- geography and high-risk segments
left, right = st.columns(2)
with left:
    st.subheader("By Region and Country")
    st.dataframe(query(f"""
        SELECT g.region, g.country, SUM(f.customer_count) AS customers,
               {CHURN_RATE} AS churn_rate_pct
        {BASE_FROM} {where}
        GROUP BY g.region, g.country ORDER BY churn_rate_pct DESC""", params),
        hide_index=True, width="stretch")
with right:
    st.subheader("Highest-risk segments")
    st.caption("Segments with at least 100 customers, by churn rate.")
    st.dataframe(query(f"""
        SELECT p.rfm_segment, e.engagement_tier, v.ltv_tier,
               SUM(f.customer_count) AS customers, {CHURN_RATE} AS churn_rate_pct,
               ROUND(SUM(CASE WHEN f.is_churned = 1 THEN f.lifetime_value ELSE 0 END), 0)
                   AS ltv_lost
        {BASE_FROM} {where}
        GROUP BY p.rfm_segment, e.engagement_tier, v.ltv_tier
        HAVING SUM(f.customer_count) >= 100
        ORDER BY churn_rate_pct DESC LIMIT 15""", params),
        hide_index=True, width="stretch")

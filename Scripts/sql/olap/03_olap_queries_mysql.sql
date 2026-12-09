-- =====================================================================
--  Sample OLAP queries for MySQL 8.0+ (run after 02_dml_mysql.sql)
--  All queries read only the star schema in churn_dw.
--  MySQL has GROUP BY ... WITH ROLLUP and GROUPING(), but no CUBE and no
--  aggregate FILTER clause, so CUBE is emulated with UNION ALL and filters
--  use SUM(CASE ...).
-- if viewing on workbench, depending on the version you use,
-- some lines show an x that are a cosmetic flag which 
	-- is not an issue with MySQL 8.0+
-- =====================================================================

-- 1. ROLL-UP  Region > Country > City, with subtotals and grand total
	-- Churn rate and lifetime value lost for every city, with subtotals per country and region, plus a grand total, in one result.
SELECT
    IF(GROUPING(g.region)  = 1, 'ALL', g.region)  AS region,
    IF(GROUPING(g.country) = 1, 'ALL', g.country) AS country,
    IF(GROUPING(g.city)    = 1, 'ALL', g.city)    AS city,
    SUM(f.customer_count)                                          AS customers,
    SUM(f.is_churned)                                              AS churned,
    ROUND(100 * SUM(f.is_churned) / SUM(f.customer_count), 1)      AS churn_rate_pct,
    ROUND(SUM(CASE WHEN f.is_churned = 1 THEN f.lifetime_value END), 0) AS ltv_lost
FROM churn_dw.fact_customer_churn_snapshot f
JOIN churn_dw.dim_geography g ON g.geo_key = f.geo_key
GROUP BY g.region, g.country, g.city WITH ROLLUP;

-- 2. CUBE (emulated)  Tenure x Engagement tier, plus totals for each and overall
	-- Churn for every combination of tenure band and engagement tier, plus totals for each on its own
SELECT * FROM (
    SELECT IF(GROUPING(c.tenure_band) = 1, 'ALL', c.tenure_band)         AS tenure_band,
           IF(GROUPING(e.engagement_tier) = 1, 'ALL', e.engagement_tier) AS engagement_tier,
           SUM(f.customer_count) AS customers,
           ROUND(100 * SUM(f.is_churned) / SUM(f.customer_count), 1) AS churn_rate_pct
    FROM churn_dw.fact_customer_churn_snapshot f
    JOIN churn_dw.dim_customer c           ON c.customer_key   = f.customer_key
    JOIN churn_dw.dim_engagement_profile e ON e.engagement_key = f.engagement_key
    GROUP BY c.tenure_band, e.engagement_tier WITH ROLLUP
    UNION ALL
    SELECT 'ALL', e.engagement_tier,
           SUM(f.customer_count),
           ROUND(100 * SUM(f.is_churned) / SUM(f.customer_count), 1)
    FROM churn_dw.fact_customer_churn_snapshot f
    JOIN churn_dw.dim_engagement_profile e ON e.engagement_key = f.engagement_key
    GROUP BY e.engagement_tier
) cube_result
ORDER BY tenure_band = 'ALL', tenure_band, engagement_tier = 'ALL', engagement_tier;

-- 3. SLICE one country, DRILL-DOWN by RFM segment and recency
SELECT p.rfm_segment, p.recency_band,
       SUM(f.customer_count) AS customers,
       ROUND(100 * SUM(f.is_churned) / SUM(f.customer_count), 1) AS churn_rate_pct,
       ROUND(AVG(f.customer_service_calls), 2) AS avg_service_calls
FROM churn_dw.fact_customer_churn_snapshot f
JOIN churn_dw.dim_geography g        ON g.geo_key              = f.geo_key
JOIN churn_dw.dim_purchase_profile p ON p.purchase_profile_key = f.purchase_profile_key
WHERE g.country = 'UK'
GROUP BY p.rfm_segment, p.recency_band
ORDER BY churn_rate_pct DESC;

-- 4. DICE  high-value, low-engagement customers in Europe and North America
SELECT g.region, v.ltv_tier, e.engagement_tier,
       SUM(f.customer_count) AS customers,
       ROUND(100 * SUM(f.is_churned) / SUM(f.customer_count), 1) AS churn_rate_pct
FROM churn_dw.fact_customer_churn_snapshot f
JOIN churn_dw.dim_geography g          ON g.geo_key        = f.geo_key
JOIN churn_dw.dim_value_tier v         ON v.value_tier_key = f.value_tier_key
JOIN churn_dw.dim_engagement_profile e ON e.engagement_key = f.engagement_key
WHERE g.region IN ('Europe & Central Asia', 'North America')
  AND v.ltv_tier IN ('Gold', 'Platinum')
  AND e.engagement_tier IN ('Dormant', 'Casual')
GROUP BY g.region, v.ltv_tier, e.engagement_tier
ORDER BY churn_rate_pct DESC;

-- 5. PIVOT  churn rate: age band (rows) x region (columns)
SELECT c.age_band,
	ROUND(100 * SUM(CASE WHEN g.region = 'North America' THEN f.is_churned END)
              / NULLIF(SUM(CASE WHEN g.region = 'North America' THEN f.customer_count END), 0), 1) AS north_america,
	ROUND(100 * SUM(CASE WHEN g.region = 'Europe & Central Asia' THEN f.is_churned END)
              / NULLIF(SUM(CASE WHEN g.region = 'Europe & Central Asia' THEN f.customer_count END), 0), 1) AS europe_central_asia,
    ROUND(100 * SUM(CASE WHEN g.region = 'East Asia & Pacific' THEN f.is_churned END)
              / NULLIF(SUM(CASE WHEN g.region = 'East Asia & Pacific' THEN f.customer_count END), 0), 1)   AS east_asia_pacific,
    ROUND(100 * SUM(CASE WHEN g.region = 'South Asia' THEN f.is_churned END)
              / NULLIF(SUM(CASE WHEN g.region = 'South Asia' THEN f.customer_count END), 0), 1)            AS south_asia

FROM churn_dw.fact_customer_churn_snapshot f
JOIN churn_dw.dim_customer c  ON c.customer_key = f.customer_key
JOIN churn_dw.dim_geography g ON g.geo_key      = f.geo_key
GROUP BY c.age_band
ORDER BY c.age_band;

-- 6. CHURN BY CITY SIZE and income group (uses city_population from Simplemaps)
SELECT g.wb_income_group,
       CASE WHEN g.city_population IS NULL     THEN 'Unknown'
            WHEN g.city_population >= 8000000  THEN 'Mega (8M+)'
            WHEN g.city_population >= 2000000  THEN 'Large (2-8M)'
            ELSE 'Mid (<2M)' END                       AS city_size,
       COUNT(DISTINCT g.geo_key)                       AS cities,
       SUM(f.customer_count)                           AS customers,
       ROUND(100 * SUM(f.is_churned) / SUM(f.customer_count), 1) AS churn_rate_pct
FROM churn_dw.fact_customer_churn_snapshot f
JOIN churn_dw.dim_geography g ON g.geo_key = f.geo_key
GROUP BY g.wb_income_group, city_size
ORDER BY g.wb_income_group, city_size;

-- 7. WINDOW FUNCTIONS  rank cities by churn rate within their region,
--    with each city's gap to the regional average
WITH city_churn AS (
    SELECT g.region, g.country, g.city,
           SUM(f.customer_count) AS customers,
           100 * SUM(f.is_churned) / SUM(f.customer_count) AS churn_rate_pct
    FROM churn_dw.fact_customer_churn_snapshot f
    JOIN churn_dw.dim_geography g ON g.geo_key = f.geo_key
    GROUP BY g.region, g.country, g.city
)
SELECT region, country, city, customers,
       ROUND(churn_rate_pct, 1) AS churn_rate_pct,
       RANK() OVER (PARTITION BY region ORDER BY churn_rate_pct DESC) AS rank_in_region,
       ROUND(churn_rate_pct - AVG(churn_rate_pct) OVER (PARTITION BY region), 1) AS vs_region_avg_pts
FROM city_churn
ORDER BY region, rank_in_region;

-- 8. WINDOW FUNCTIONS  lifetime-value deciles: churn rate per decile and the
--    cumulative share of all lifetime value lost to churn
WITH ranked AS (
    SELECT f.lifetime_value, f.is_churned,
           NTILE(10) OVER (ORDER BY f.lifetime_value DESC) AS ltv_decile
    FROM churn_dw.fact_customer_churn_snapshot f
    WHERE f.lifetime_value IS NOT NULL
), by_decile AS (
    SELECT ltv_decile,
           COUNT(*) AS customers,
           ROUND(100 * AVG(is_churned), 1) AS churn_rate_pct,
           SUM(CASE WHEN is_churned = 1 THEN lifetime_value ELSE 0 END) AS ltv_lost
    FROM ranked
    GROUP BY ltv_decile
)
SELECT ltv_decile, customers, churn_rate_pct, ROUND(ltv_lost, 0) AS ltv_lost,
       ROUND(100 * SUM(ltv_lost) OVER (ORDER BY ltv_decile) / SUM(ltv_lost) OVER (), 1)
           AS cumulative_pct_of_ltv_lost
FROM by_decile
ORDER BY ltv_decile;
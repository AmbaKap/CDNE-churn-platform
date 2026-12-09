-- =====================================================================
--  E-commerce Customer Churn | OLAP Star Schema | DML for MySQL 8.0+
--
--  Reads from schema churn_staging, writes the star schema in churn_dw.
--  No default database is needed: every name is schema-qualified.
--
--  Prerequisites
--    1. Scripts/sql/olap/01_ddl_mysql.sql has been run
--    2. The staging tables are loaded: stg_customer, stg_city_population and
--       stg_country_ref (the World Bank income groups), by the pipeline's
--       'stage' step or: python Scripts/load_staging.py
--    The script stops immediately with a clear error if staging is empty.
--
--  Optional: set the snapshot date before running
-- the default snapshot date is 2025-12-13, which is when the source dataset was last updated.
-- e.g. in the mysql client:
	-- SET @snapshot_date = '2026-03-31';

-- SOURCE Scripts/sql/olap/02_dml_mysql.sql;

-- if viewing on workbench: depending on the version you use,
-- some lines show an x that are a cosmetic flag which is not an issue with MySQL 8.0+
-- =====================================================================

SET NAMES utf8mb4;
-- MySQL Workbench enables "safe updates" by default, which blocks DELETE without a key in WHERE
SET SESSION sql_safe_updates = 0;
SET @snapshot_date := COALESCE(@snapshot_date, '2025-12-13');
SET @snapshot_date := CAST(@snapshot_date AS DATE);
SET SESSION cte_max_recursion_depth = 20000;

-- ---------------------------------------------------------------------
-- Preflight: stop with a readable error if staging hasn't been loaded.
-- Inserting NULL into the NOT NULL column fails with:
--   "Column 'stage_step_must_run_before_dml' cannot be null"
-- ---------------------------------------------------------------------
DELETE FROM churn_staging.wrk_preflight;
INSERT INTO churn_staging.wrk_preflight (stage_step_must_run_before_dml)
SELECT IF((SELECT COUNT(*) FROM churn_staging.stg_customer) > 0
          AND (SELECT COUNT(*) FROM churn_staging.stg_country_ref) > 0, 1, NULL);

START TRANSACTION;

-- ---------------------------------------------------------------------
-- 0. Clear targets (child tables first so foreign keys are respected)
-- ---------------------------------------------------------------------
DELETE FROM churn_dw.fact_customer_churn_snapshot;
DELETE FROM churn_dw.dim_customer;
DELETE FROM churn_dw.dim_geography;
DELETE FROM churn_dw.dim_engagement_profile;
DELETE FROM churn_dw.dim_purchase_profile;
DELETE FROM churn_dw.dim_value_tier;
DELETE FROM churn_dw.dim_date;
DELETE FROM churn_staging.wrk_customer_banded;

-- ---------------------------------------------------------------------
-- 1. Country reference: loaded into churn_staging.stg_country_ref by the
--    stage step from the World Bank API (ingested by Scripts/ingest.py).
--    Nothing to do here.
-- ---------------------------------------------------------------------

-- ---------------------------------------------------------------------
-- 2. Work table: derive every band measure per customer
--    Low / Medium / High rule: value <= low cut is Low, <= high cut is Medium, else High.
--    NULL values become 'Unknown'.
-- ---------------------------------------------------------------------
INSERT INTO churn_staging.wrk_customer_banded (
    customer_id, age_band, generation, tenure_band,
    login_freq_band, session_duration_band, app_usage_band, email_open_band,
    social_engagement_band, engagement_tier,
    recency_band, frequency_band, aov_band, discount_usage_band, returns_band,
    cart_abandon_band, rfm_segment,
    ltv_tier, credit_balance_band, payment_diversity_band)
WITH base AS (
    SELECT
        s.*,
        CASE WHEN s.login_frequency IS NULL THEN 'Unknown'
             WHEN s.login_frequency <= 5  THEN 'Low' WHEN s.login_frequency <= 15 THEN 'Medium' ELSE 'High' END AS b_login,
        CASE WHEN s.session_duration_avg IS NULL THEN 'Unknown'
             WHEN s.session_duration_avg <= 20 THEN 'Low' WHEN s.session_duration_avg <= 35 THEN 'Medium' ELSE 'High' END AS b_session,
        CASE WHEN s.mobile_app_usage IS NULL THEN 'Unknown'
             WHEN s.mobile_app_usage <= 12 THEN 'Low' WHEN s.mobile_app_usage <= 25 THEN 'Medium' ELSE 'High' END AS b_app,
        CASE WHEN s.email_open_rate IS NULL THEN 'Unknown'
             WHEN s.email_open_rate <= 10 THEN 'Low' WHEN s.email_open_rate <= 30 THEN 'Medium' ELSE 'High' END AS b_email,
        CASE WHEN s.social_media_engagement_score IS NULL THEN 'Unknown'
             WHEN s.social_media_engagement_score <= 15 THEN 'Low' WHEN s.social_media_engagement_score <= 45 THEN 'Medium' ELSE 'High' END AS b_social,
        CASE WHEN s.days_since_last_purchase IS NULL THEN 'Unknown'
             WHEN s.days_since_last_purchase <= 14 THEN '0-14d'
             WHEN s.days_since_last_purchase <= 30 THEN '15-30d'
             WHEN s.days_since_last_purchase <= 60 THEN '31-60d'
             WHEN s.days_since_last_purchase <= 90 THEN '61-90d'
             ELSE '>90d' END AS b_recency,
        CASE WHEN s.total_purchases IS NULL THEN 'Unknown'
             WHEN s.total_purchases <= 8 THEN 'Low' WHEN s.total_purchases <= 17 THEN 'Medium' ELSE 'High' END AS b_frequency
    FROM churn_staging.stg_customer s
),
scored AS (
    SELECT
        b.*,
        (CASE b_login   WHEN 'Low' THEN 0 WHEN 'High' THEN 2 ELSE 1 END
       + CASE b_session WHEN 'Low' THEN 0 WHEN 'High' THEN 2 ELSE 1 END
       + CASE b_app     WHEN 'Low' THEN 0 WHEN 'High' THEN 2 ELSE 1 END
       + CASE b_email   WHEN 'Low' THEN 0 WHEN 'High' THEN 2 ELSE 1 END
       + CASE b_social  WHEN 'Low' THEN 0 WHEN 'High' THEN 2 ELSE 1 END) AS engagement_points
    FROM base b
)
SELECT
    customer_id,
    CASE WHEN age IS NULL THEN 'Unknown'
         WHEN age <= 24 THEN '13-24' WHEN age <= 34 THEN '25-34' WHEN age <= 44 THEN '35-44'
         WHEN age <= 54 THEN '45-54' WHEN age <= 64 THEN '55-64' ELSE '65+' END,
    CASE WHEN age IS NULL THEN 'Unknown'
         WHEN YEAR(@snapshot_date) - age <= 1964 THEN 'Boomer+'
         WHEN YEAR(@snapshot_date) - age <= 1980 THEN 'Gen X'
         WHEN YEAR(@snapshot_date) - age <= 1996 THEN 'Millennial'
         WHEN YEAR(@snapshot_date) - age <= 2012 THEN 'Gen Z'
         ELSE 'Gen Alpha' END,
    CASE WHEN membership_years <= 1 THEN '0-1y' WHEN membership_years <= 2 THEN '1-2y'
         WHEN membership_years <= 4 THEN '2-4y' WHEN membership_years <= 6 THEN '4-6y'
         ELSE '6y+' END,
    b_login, b_session, b_app, b_email, b_social,
    CASE WHEN engagement_points <= 2 THEN 'Dormant' WHEN engagement_points <= 4 THEN 'Casual'
         WHEN engagement_points <= 7 THEN 'Engaged' ELSE 'Champion' END,
    b_recency,
    b_frequency,
    CASE WHEN average_order_value IS NULL THEN 'Unknown'
         WHEN average_order_value <= 87 THEN 'Low' WHEN average_order_value <= 145 THEN 'Medium' ELSE 'High' END,
    CASE WHEN discount_usage_rate IS NULL THEN 'Unknown'
         WHEN discount_usage_rate <= 25 THEN 'Low' WHEN discount_usage_rate <= 57 THEN 'Medium' ELSE 'High' END,
    CASE WHEN returns_rate IS NULL THEN 'Unknown'
         WHEN returns_rate <= 3 THEN 'Low' WHEN returns_rate <= 9 THEN 'Medium' ELSE 'High' END,
    CASE WHEN cart_abandonment_rate IS NULL THEN 'Unknown'
         WHEN cart_abandonment_rate <= 46 THEN 'Low' WHEN cart_abandonment_rate <= 69 THEN 'Medium' ELSE 'High' END,
    CASE WHEN b_recency = 'Unknown' THEN 'Unknown'
         WHEN b_recency IN ('0-14d', '15-30d') AND b_frequency = 'High' THEN 'Champions'
         WHEN b_recency IN ('0-14d', '15-30d', '31-60d') AND b_frequency IN ('Medium', 'High') THEN 'Loyal'
         WHEN b_recency = '61-90d' OR (b_recency = '>90d' AND b_frequency IN ('Medium', 'High')) THEN 'At Risk'
         WHEN b_recency = '>90d' THEN 'Hibernating'
         ELSE 'Needs Attention' END,
    CASE WHEN lifetime_value IS NULL THEN 'Unknown'
         WHEN lifetime_value <= 790 THEN 'Bronze' WHEN lifetime_value <= 1245 THEN 'Silver'
         WHEN lifetime_value <= 1875 THEN 'Gold' ELSE 'Platinum' END,
    CASE WHEN credit_balance IS NULL THEN 'Unknown'
         WHEN credit_balance <= 1050 THEN 'Low' WHEN credit_balance <= 2790 THEN 'Medium' ELSE 'High' END,
    CASE WHEN payment_method_diversity IS NULL THEN 'Unknown'
         WHEN payment_method_diversity <= 1 THEN 'Single' WHEN payment_method_diversity = 2 THEN 'Dual'
         ELSE 'Multi' END
FROM scored;

-- ---------------------------------------------------------------------
-- 3. DIM_DATE: every day from 1 Jan of snapshot year (Q1 starts then) to the snapshot date
-- ---------------------------------------------------------------------
INSERT INTO churn_dw.dim_date (date_key, full_date, quarter_num, quarter_label, year_quarter, year_num, season_northern)
WITH RECURSIVE days (d) AS (
    SELECT MAKEDATE(YEAR(@snapshot_date), 1)
    UNION ALL
    SELECT d + INTERVAL 1 DAY FROM days WHERE d < @snapshot_date
)
SELECT
    CAST(DATE_FORMAT(d, '%Y%m%d') AS UNSIGNED),
    d,
    QUARTER(d),
    CONCAT('Q', QUARTER(d)),
    CONCAT(YEAR(d), '-Q', QUARTER(d)),
    YEAR(d),
	CASE QUARTER(d) WHEN 1 THEN 'Winter' WHEN 2 THEN 'Spring'
		WHEN 3 THEN 'Summer' ELSE 'Autumn' END
FROM days;

-- ---------------------------------------------------------------------
-- 4. DIM_GEOGRAPHY
-- ---------------------------------------------------------------------
INSERT INTO churn_dw.dim_geography (city, country, region, wb_income_group, city_population)
SELECT gc.city, gc.country, r.region, r.wb_income_group, p.city_population
FROM (SELECT DISTINCT country, city FROM churn_staging.stg_customer) gc
JOIN churn_staging.stg_country_ref          r ON r.country = gc.country
LEFT JOIN churn_staging.stg_city_population p ON p.country = gc.country AND p.city = gc.city
ORDER BY r.region, gc.country, gc.city;

-- ---------------------------------------------------------------------
-- 5. DIM_CUSTOMER
-- ---------------------------------------------------------------------
INSERT INTO churn_dw.dim_customer (customer_id, gender, age, age_band, generation, membership_years,
                          tenure_band, signup_quarter, dq_age_flag, dq_rate_clipped_flag,
                          dq_purchases_invalid_flag, effective_from, effective_to, is_current)
SELECT s.customer_id, s.gender, s.age, w.age_band, w.generation, s.membership_years,
       w.tenure_band, s.signup_quarter, s.dq_age_flag, s.dq_rate_clipped_flag,
       s.dq_purchases_invalid_flag, @snapshot_date, '9999-12-31', 1
FROM churn_staging.stg_customer s
JOIN churn_staging.wrk_customer_banded w ON w.customer_id = s.customer_id
ORDER BY s.customer_id;

-- ---------------------------------------------------------------------
-- 6. Junk dimensions: one row per band combination that actually occurs
-- ---------------------------------------------------------------------
INSERT INTO churn_dw.dim_engagement_profile (login_freq_band, session_duration_band, app_usage_band,
                                    email_open_band, social_engagement_band, engagement_tier)
SELECT DISTINCT login_freq_band, session_duration_band, app_usage_band,
                email_open_band, social_engagement_band, engagement_tier
FROM churn_staging.wrk_customer_banded
ORDER BY engagement_tier, login_freq_band, session_duration_band, app_usage_band,
         email_open_band, social_engagement_band;

INSERT INTO churn_dw.dim_purchase_profile (recency_band, frequency_band, aov_band, discount_usage_band,
                                  returns_band, cart_abandon_band, rfm_segment)
SELECT DISTINCT recency_band, frequency_band, aov_band, discount_usage_band,
                returns_band, cart_abandon_band, rfm_segment
FROM churn_staging.wrk_customer_banded
ORDER BY rfm_segment, recency_band, frequency_band, aov_band, discount_usage_band,
         returns_band, cart_abandon_band;

INSERT INTO churn_dw.dim_value_tier (ltv_tier, credit_balance_band, payment_diversity_band)
SELECT DISTINCT ltv_tier, credit_balance_band, payment_diversity_band
FROM churn_staging.wrk_customer_banded
ORDER BY ltv_tier, credit_balance_band, payment_diversity_band;

-- ---------------------------------------------------------------------
-- 7. FACT_CUSTOMER_CHURN_SNAPSHOT
-- ---------------------------------------------------------------------
INSERT INTO churn_dw.fact_customer_churn_snapshot (
    snapshot_date_key, customer_key, geo_key, engagement_key,
    purchase_profile_key, value_tier_key, customer_count, is_churned,
    login_frequency, session_duration_avg, pages_per_session, mobile_app_usage,
    social_engagement_score, email_open_rate, cart_abandonment_rate, discount_usage_rate,
    returns_rate, days_since_last_purchase, total_purchases, average_order_value,
    est_purchase_revenue, lifetime_value, credit_balance, wishlist_items,
    customer_service_calls, product_reviews_written, payment_method_diversity)
SELECT
    CAST(DATE_FORMAT(@snapshot_date, '%Y%m%d') AS UNSIGNED),
    c.customer_key, g.geo_key, e.engagement_key, p.purchase_profile_key, v.value_tier_key,
    1, s.churned,
    s.login_frequency, s.session_duration_avg, s.pages_per_session, s.mobile_app_usage,
    s.social_media_engagement_score, s.email_open_rate, s.cart_abandonment_rate,
    s.discount_usage_rate, s.returns_rate, s.days_since_last_purchase, s.total_purchases,
    s.average_order_value, ROUND(s.total_purchases * s.average_order_value, 2),
    s.lifetime_value, s.credit_balance, s.wishlist_items, s.customer_service_calls,
    s.product_reviews_written, s.payment_method_diversity
FROM churn_staging.stg_customer s
JOIN churn_staging.wrk_customer_banded    w ON w.customer_id = s.customer_id
JOIN churn_dw.dim_customer           c ON c.customer_id = s.customer_id AND c.is_current = 1
JOIN churn_dw.dim_geography          g ON g.country = s.country AND g.city = s.city
JOIN churn_dw.dim_engagement_profile e ON e.login_freq_band        = w.login_freq_band
                             AND e.session_duration_band  = w.session_duration_band
                             AND e.app_usage_band         = w.app_usage_band
                             AND e.email_open_band        = w.email_open_band
                             AND e.social_engagement_band = w.social_engagement_band
JOIN churn_dw.dim_purchase_profile   p ON p.recency_band        = w.recency_band
                             AND p.frequency_band      = w.frequency_band
                             AND p.aov_band            = w.aov_band
                             AND p.discount_usage_band = w.discount_usage_band
                             AND p.returns_band        = w.returns_band
                             AND p.cart_abandon_band   = w.cart_abandon_band
JOIN churn_dw.dim_value_tier         v ON v.ltv_tier               = w.ltv_tier
                             AND v.credit_balance_band    = w.credit_balance_band
                             AND v.payment_diversity_band = w.payment_diversity_band;

COMMIT;

-- ---------------------------------------------------------------------
-- 8. Load report
-- ---------------------------------------------------------------------
SELECT 'churn_staging.stg_customer'                 AS table_name, COUNT(*) AS row_count FROM churn_staging.stg_customer
UNION ALL SELECT 'churn_staging.stg_country_ref',      COUNT(*) FROM churn_staging.stg_country_ref
UNION ALL SELECT 'churn_dw.dim_date',                     COUNT(*) FROM churn_dw.dim_date
UNION ALL SELECT 'churn_dw.dim_geography',                COUNT(*) FROM churn_dw.dim_geography
UNION ALL SELECT 'churn_dw.dim_customer',                 COUNT(*) FROM churn_dw.dim_customer
UNION ALL SELECT 'churn_dw.dim_engagement_profile',       COUNT(*) FROM churn_dw.dim_engagement_profile
UNION ALL SELECT 'churn_dw.dim_purchase_profile',         COUNT(*) FROM churn_dw.dim_purchase_profile
UNION ALL SELECT 'churn_dw.dim_value_tier',               COUNT(*) FROM churn_dw.dim_value_tier
UNION ALL SELECT 'churn_dw.fact_customer_churn_snapshot', COUNT(*) FROM churn_dw.fact_customer_churn_snapshot;

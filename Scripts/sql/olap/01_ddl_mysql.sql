-- =====================================================================
--  E-commerce Customer Churn | OLAP Star Schema | DDL for MySQL 8.0+
--  Target: Google Cloud SQL for MySQL (8.0 or 8.4) or any MySQL 8.0+
--
--  Two schemas (in MySQL a schema is a database):
--    churn_dw       the OLAP star schema only: 1 fact table, 6 dimensions,
--                   and the vw_churn_features view
--    churn_staging  load and transformation tables (stg_*, wrk_*), kept out
--                   of the star so the warehouse contains only star objects
--
--  Every object name is schema-qualified, so no default database is needed:
--      mysql -h 127.0.0.1 -u <user> -p < Scripts/sql/olap/01_ddl_mysql.sql
--  or open the file in MySQL Workbench / Cloud SQL Studio and Execute All.
--
--  This script DROPS and recreates every table and view it owns.
-- =====================================================================

CREATE DATABASE IF NOT EXISTS churn_staging CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS churn_dw      CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

SET NAMES utf8mb4;

-- ---------------------------------------------------------------------
-- Drop in dependency order (view, fact, dimensions, work, staging)
-- ---------------------------------------------------------------------
DROP VIEW  IF EXISTS churn_dw.vw_churn_features;
DROP TABLE IF EXISTS churn_dw.fact_customer_churn_snapshot;
DROP TABLE IF EXISTS churn_dw.dim_customer;
DROP TABLE IF EXISTS churn_dw.dim_geography;
DROP TABLE IF EXISTS churn_dw.dim_engagement_profile;
DROP TABLE IF EXISTS churn_dw.dim_purchase_profile;
DROP TABLE IF EXISTS churn_dw.dim_value_tier;
DROP TABLE IF EXISTS churn_dw.dim_date;
DROP TABLE IF EXISTS churn_staging.wrk_customer_banded;
DROP TABLE IF EXISTS churn_staging.wrk_preflight;
DROP TABLE IF EXISTS churn_staging.stg_country_ref;
DROP TABLE IF EXISTS churn_staging.stg_city_population;
DROP TABLE IF EXISTS churn_staging.stg_customer;

-- =====================================================================
-- SCHEMA churn_staging : STAGING LAYER (loaded from data/clean/*.csv by Scripts/load_staging.py)
-- =====================================================================

-- Cleaned churn dataset: one row per customer
CREATE TABLE churn_staging.stg_customer (
    customer_id                     VARCHAR(10)   NOT NULL,
    age                             SMALLINT      NULL,
    gender                          VARCHAR(10)   NOT NULL,
    country                         VARCHAR(40)   NOT NULL,
    city                            VARCHAR(60)   NOT NULL,
    membership_years                DECIMAL(4,1)  NOT NULL,
    login_frequency                 SMALLINT      NOT NULL,
    session_duration_avg            DECIMAL(6,1)  NULL,
    pages_per_session               DECIMAL(6,1)  NULL,
    cart_abandonment_rate           DECIMAL(6,2)  NOT NULL,
    wishlist_items                  SMALLINT      NULL,
    total_purchases                 DECIMAL(8,1)  NULL,
    average_order_value             DECIMAL(10,2) NOT NULL,
    days_since_last_purchase        SMALLINT      NULL,
    discount_usage_rate             DECIMAL(6,2)  NULL,
    returns_rate                    DECIMAL(6,2)  NULL,
    email_open_rate                 DECIMAL(6,2)  NULL,
    customer_service_calls          SMALLINT      NULL,
    product_reviews_written         SMALLINT      NULL,
    social_media_engagement_score   DECIMAL(6,1)  NULL,
    mobile_app_usage                DECIMAL(6,1)  NULL,
    payment_method_diversity        SMALLINT      NULL,
    lifetime_value                  DECIMAL(12,2) NOT NULL,
    credit_balance                  DECIMAL(12,2) NULL,
    churned                         TINYINT       NOT NULL,
    signup_quarter                  CHAR(2)       NOT NULL,
    dq_age_flag                     TINYINT(1)    NOT NULL DEFAULT 0,
    dq_rate_clipped_flag            TINYINT(1)    NOT NULL DEFAULT 0,
    dq_purchases_invalid_flag       TINYINT(1)    NOT NULL DEFAULT 0,
    PRIMARY KEY (customer_id),
    CONSTRAINT ck_stg_churned  CHECK (churned IN (0, 1)),
    CONSTRAINT ck_stg_quarter  CHECK (signup_quarter IN ('Q1', 'Q2', 'Q3', 'Q4'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- City population from Simplemaps Basic World Cities (CC BY 4.0), cleaned in Python
CREATE TABLE churn_staging.stg_city_population (
    country             VARCHAR(40)  NOT NULL,
    city                VARCHAR(60)  NOT NULL,
    city_population     BIGINT       NULL,
    match_status        VARCHAR(25)  NOT NULL,      -- matched / unmatched / matched_no_population / source_missing
    PRIMARY KEY (country, city)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- Country reference: World Bank region + World Bank income group (from the API)
CREATE TABLE churn_staging.stg_country_ref (
    country             VARCHAR(40)  NOT NULL,
    region              VARCHAR(60)  NOT NULL,
    wb_income_group     VARCHAR(25)  NOT NULL,
    PRIMARY KEY (country)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- =====================================================================
-- SCHEMA churn_staging : WORK LAYER (built by the DML script)
-- =====================================================================
-- One-row check table: the DML inserts NULL here when staging is empty, which fails
-- with a readable column name instead of a confusing error later on
CREATE TABLE churn_staging.wrk_preflight (
    stage_step_must_run_before_dml  TINYINT NOT NULL
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

CREATE TABLE churn_staging.wrk_customer_banded (
    customer_id             VARCHAR(10)  NOT NULL,
    age_band                VARCHAR(10)  NOT NULL,
    generation              VARCHAR(12)  NOT NULL,
    tenure_band             VARCHAR(10)  NOT NULL,
    login_freq_band         VARCHAR(10)  NOT NULL,
    session_duration_band   VARCHAR(10)  NOT NULL,
    app_usage_band          VARCHAR(10)  NOT NULL,
    email_open_band         VARCHAR(10)  NOT NULL,
    social_engagement_band  VARCHAR(10)  NOT NULL,
    engagement_tier         VARCHAR(10)  NOT NULL,
    recency_band            VARCHAR(10)  NOT NULL,
    frequency_band          VARCHAR(10)  NOT NULL,
    aov_band                VARCHAR(10)  NOT NULL,
    discount_usage_band     VARCHAR(10)  NOT NULL,
    returns_band            VARCHAR(10)  NOT NULL,
    cart_abandon_band       VARCHAR(10)  NOT NULL,
    rfm_segment             VARCHAR(16)  NOT NULL,
    ltv_tier                VARCHAR(10)  NOT NULL,
    credit_balance_band     VARCHAR(10)  NOT NULL,
    payment_diversity_band  VARCHAR(10)  NOT NULL,
    PRIMARY KEY (customer_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- =====================================================================
-- SCHEMA churn_dw : OLAP STAR SCHEMA
--   Every dimension joins directly to the fact table (no dimension-to-dimension
--   joins), so the model is a pure star rather than a snowflake.
--
--                      dim_date (snapshot)
--                                \       
--      dim_customer ---- fact_customer_churn_snapshot ---- dim_geography
--                       /            |            \
--     dim_engagement_profile  dim_purchase_profile  dim_value_tier
-- =====================================================================

-- DIM_DATE (creates snapshot date)
-- snapshot is the date that these values were collected. its default will be 2025-12-13, as that's the date the dataset was last updated.
CREATE TABLE churn_dw.dim_date (
    date_key            INT          NOT NULL,          -- yyyymmdd
    full_date           DATE         NOT NULL,
    quarter_num         TINYINT      NOT NULL,
    quarter_label       CHAR(2)      NOT NULL,          -- ex: Q1..Q4
    year_quarter        CHAR(7)      NOT NULL,          -- ex: 2025-Q4
    year_num            SMALLINT     NOT NULL,    -- year of the snapshot date
    season_northern     VARCHAR(6)   NOT NULL, -- estimated from quarter
    PRIMARY KEY (date_key),
    UNIQUE KEY uq_dim_date_full_date (full_date)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- DIM_GEOGRAPHY (hierarchy: Region > Country > City)
CREATE TABLE churn_dw.dim_geography (
    geo_key             INT          NOT NULL AUTO_INCREMENT,
    city                VARCHAR(60)  NOT NULL,
    country             VARCHAR(40)  NOT NULL,
    region              VARCHAR(60)  NOT NULL,
    wb_income_group     VARCHAR(25)  NOT NULL,
    city_population     BIGINT       NULL,              -- Simplemaps, NULL if unmatched
    PRIMARY KEY (geo_key),
    UNIQUE KEY uq_dim_geography (country, city)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- DIM_CUSTOMER (SCD Type 2 ready)
CREATE TABLE churn_dw.dim_customer (
    customer_key                INT          NOT NULL AUTO_INCREMENT,
    customer_id                 VARCHAR(10)  NOT NULL,
    gender                      VARCHAR(10)  NOT NULL,
    age                         SMALLINT     NULL,
    age_band                    VARCHAR(10)  NOT NULL,
    generation                  VARCHAR(12)  NOT NULL,
    membership_years            DECIMAL(4,1) NOT NULL,
    tenure_band                 VARCHAR(10)  NOT NULL,
    signup_quarter              CHAR(2)      NOT NULL,
    dq_age_flag                 TINYINT(1)   NOT NULL,
    dq_rate_clipped_flag        TINYINT(1)   NOT NULL,
    dq_purchases_invalid_flag   TINYINT(1)   NOT NULL,
    effective_from              DATE         NOT NULL,
    effective_to                DATE         NOT NULL,
    is_current                  TINYINT(1)   NOT NULL,
    PRIMARY KEY (customer_key),
    UNIQUE KEY uq_dim_customer_version (customer_id, effective_from)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- DIM_ENGAGEMENT_PROFILE (junk dimension)
CREATE TABLE churn_dw.dim_engagement_profile (
    engagement_key          INT          NOT NULL AUTO_INCREMENT,
    login_freq_band         VARCHAR(10)  NOT NULL,
    session_duration_band   VARCHAR(10)  NOT NULL,
    app_usage_band          VARCHAR(10)  NOT NULL,
    email_open_band         VARCHAR(10)  NOT NULL,
    social_engagement_band  VARCHAR(10)  NOT NULL,
    engagement_tier         VARCHAR(10)  NOT NULL,
    PRIMARY KEY (engagement_key),
    UNIQUE KEY uq_dim_engagement (login_freq_band, session_duration_band, app_usage_band,
                                  email_open_band, social_engagement_band)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- DIM_PURCHASE_PROFILE (junk dimension: RFM and shopping friction)
CREATE TABLE churn_dw.dim_purchase_profile (
    purchase_profile_key    INT          NOT NULL AUTO_INCREMENT,
    recency_band            VARCHAR(10)  NOT NULL,
    frequency_band          VARCHAR(10)  NOT NULL,
    aov_band                VARCHAR(10)  NOT NULL,
    discount_usage_band     VARCHAR(10)  NOT NULL,
    returns_band            VARCHAR(10)  NOT NULL,
    cart_abandon_band       VARCHAR(10)  NOT NULL,
    rfm_segment             VARCHAR(16)  NOT NULL,
    PRIMARY KEY (purchase_profile_key),
    UNIQUE KEY uq_dim_purchase (recency_band, frequency_band, aov_band,
                                discount_usage_band, returns_band, cart_abandon_band)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- DIM_VALUE_TIER (junk dimension: monetary profile)
CREATE TABLE churn_dw.dim_value_tier (
    value_tier_key          INT          NOT NULL AUTO_INCREMENT,
    ltv_tier                VARCHAR(10)  NOT NULL,
    credit_balance_band     VARCHAR(10)  NOT NULL,
    payment_diversity_band  VARCHAR(10)  NOT NULL,
    PRIMARY KEY (value_tier_key),
    UNIQUE KEY uq_dim_value_tier (ltv_tier, credit_balance_band, payment_diversity_band)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- FACT_CUSTOMER_CHURN_SNAPSHOT
-- Grain: one customer at one snapshot date (periodic snapshot)
-- Additivity: A = additive, S = semi-additive (not across snapshots), N = non-additive
CREATE TABLE churn_dw.fact_customer_churn_snapshot (
    snapshot_date_key           INT           NOT NULL,
    customer_key                INT           NOT NULL,
    geo_key                     INT           NOT NULL,
    engagement_key              INT           NOT NULL,
    purchase_profile_key        INT           NOT NULL,
    value_tier_key              INT           NOT NULL,
    customer_count              TINYINT       NOT NULL DEFAULT 1,   -- A
    is_churned                  TINYINT       NOT NULL,             -- A (target 0/1)
    login_frequency             SMALLINT      NULL,                 -- N
    session_duration_avg        DECIMAL(6,1)  NULL,                 -- N
    pages_per_session           DECIMAL(6,1)  NULL,                 -- N
    mobile_app_usage            DECIMAL(6,1)  NULL,                 -- N
    social_engagement_score     DECIMAL(6,1)  NULL,                 -- N
    email_open_rate             DECIMAL(6,2)  NULL,                 -- N
    cart_abandonment_rate       DECIMAL(6,2)  NULL,                 -- N
    discount_usage_rate         DECIMAL(6,2)  NULL,                 -- N
    returns_rate                DECIMAL(6,2)  NULL,                 -- N
    days_since_last_purchase    SMALLINT      NULL,                 -- N
    total_purchases             DECIMAL(8,1)  NULL,                 -- A
    average_order_value         DECIMAL(10,2) NULL,                 -- N
    est_purchase_revenue        DECIMAL(14,2) NULL,                 -- A
    lifetime_value              DECIMAL(12,2) NULL,                 -- A
    credit_balance              DECIMAL(12,2) NULL,                 -- S
    wishlist_items              SMALLINT      NULL,                 -- A
    customer_service_calls      SMALLINT      NULL,                 -- A
    product_reviews_written     SMALLINT      NULL,                 -- A
    payment_method_diversity    SMALLINT      NULL,                 -- N
    churn_probability           DECIMAL(5,4)  NULL,                 -- model write-back
    churn_risk_band             VARCHAR(8)    NULL,
    PRIMARY KEY (snapshot_date_key, customer_key),
    KEY ix_fact_customer (customer_key),
    KEY ix_fact_geo (geo_key),
    KEY ix_fact_engagement (engagement_key),
    KEY ix_fact_purchase (purchase_profile_key),
    KEY ix_fact_value (value_tier_key),
    CONSTRAINT fk_fact_snapshot_date FOREIGN KEY (snapshot_date_key)    REFERENCES churn_dw.dim_date (date_key),
    CONSTRAINT fk_fact_customer      FOREIGN KEY (customer_key)         REFERENCES churn_dw.dim_customer (customer_key),
    CONSTRAINT fk_fact_geography     FOREIGN KEY (geo_key)              REFERENCES churn_dw.dim_geography (geo_key),
    CONSTRAINT fk_fact_engagement    FOREIGN KEY (engagement_key)       REFERENCES churn_dw.dim_engagement_profile (engagement_key),
    CONSTRAINT fk_fact_purchase      FOREIGN KEY (purchase_profile_key) REFERENCES churn_dw.dim_purchase_profile (purchase_profile_key),
    CONSTRAINT fk_fact_value_tier    FOREIGN KEY (value_tier_key)       REFERENCES churn_dw.dim_value_tier (value_tier_key),
    CONSTRAINT ck_fact_churned       CHECK (is_churned IN (0, 1)),
    CONSTRAINT ck_fact_probability   CHECK (churn_probability IS NULL OR churn_probability BETWEEN 0 AND 1)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- =====================================================================
-- FLAT ML FEATURE VIEW (one row per customer snapshot)
-- =====================================================================
CREATE VIEW churn_dw.vw_churn_features AS
SELECT
    f.*,
    c.customer_id, c.gender, c.age, c.age_band, c.generation, c.tenure_band,
    c.membership_years, c.signup_quarter,
    g.country, g.city, g.region, g.wb_income_group, g.city_population,
    e.login_freq_band, e.session_duration_band, e.app_usage_band,
    e.email_open_band, e.social_engagement_band, e.engagement_tier,
    p.recency_band, p.frequency_band, p.aov_band, p.discount_usage_band,
    p.returns_band, p.cart_abandon_band, p.rfm_segment,
    v.ltv_tier, v.credit_balance_band, v.payment_diversity_band
FROM churn_dw.fact_customer_churn_snapshot f
JOIN churn_dw.dim_customer           c ON c.customer_key         = f.customer_key
JOIN churn_dw.dim_geography          g ON g.geo_key              = f.geo_key
JOIN churn_dw.dim_engagement_profile e ON e.engagement_key       = f.engagement_key
JOIN churn_dw.dim_purchase_profile   p ON p.purchase_profile_key = f.purchase_profile_key
JOIN churn_dw.dim_value_tier         v ON v.value_tier_key       = f.value_tier_key;

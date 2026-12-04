-- =====================================================================
--  E-commerce platform | OLTP (transactional) schema | DDL for MySQL 8.0+
--  Target: Google Cloud SQL for MySQL (8.0 or 8.4) or any MySQL 8.0+
--
--  Schema: churn_oltp (separate from the churn_dw / churn_staging warehouse)
--
--  The operational database whose events would produce the project's data.
--  Only variables from the project's datasets are modelled:
--    [churn]      ecommerce_customer_churn_dataset.csv
--    [simplemaps] worldcities.csv (Simplemaps Basic World Cities)
--    [reference]  region and World Bank FY2027 income group (as in the DML)
--  plus OLTP plumbing that any transactional system needs:
--    [txn]        surrogate keys, event timestamps, statuses and audit columns
--                 (created_at, updated_at, removed_at, ...) - hypothetical,
--                 included to show how events are recorded one at a time
--
--  Every column is tagged with its source. The churn dataset's aggregate
--  columns (rates, averages, counts, totals) are NOT stored: they are
--  calculated from these event tables - see the mapping at the end.
--
--  Design principles
--    * Third normal form: each fact is stored once.
--    * Foreign keys on every relationship, CHECK constraints on value ranges.
--    * Money as DECIMAL. Timestamps in UTC as DATETIME.
--    * Store credit is a ledger: the balance is the SUM of its entries.
--
--  Run:   mysql -h 127.0.0.1 -u <user> -p < oltp_ddl_mysql.sql
--  or open in MySQL Workbench / Cloud SQL Studio and Execute All.
-- =====================================================================
DROP DATABASE IF EXISTS churn_oltp;
CREATE DATABASE IF NOT EXISTS churn_oltp CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

SET NAMES utf8mb4;

-- ---------------------------------------------------------------------
-- Drop in dependency order (children first)
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS churn_oltp.store_credit_ledger;
DROP TABLE IF EXISTS churn_oltp.social_engagement_score;
DROP TABLE IF EXISTS churn_oltp.product_review;
DROP TABLE IF EXISTS churn_oltp.support_call;
DROP TABLE IF EXISTS churn_oltp.email_message;
DROP TABLE IF EXISTS churn_oltp.order_return;
DROP TABLE IF EXISTS churn_oltp.customer_order;
DROP TABLE IF EXISTS churn_oltp.payment_method;
DROP TABLE IF EXISTS churn_oltp.wishlist_item;
DROP TABLE IF EXISTS churn_oltp.cart;
DROP TABLE IF EXISTS churn_oltp.login_session;
DROP TABLE IF EXISTS churn_oltp.customer;
DROP TABLE IF EXISTS churn_oltp.city;
DROP TABLE IF EXISTS churn_oltp.country;
DROP TABLE IF EXISTS churn_oltp.region;

-- =====================================================================
-- 1. GEOGRAPHY (reference data)
-- =====================================================================
CREATE TABLE churn_oltp.region (
    region_id           SMALLINT     NOT NULL AUTO_INCREMENT,            -- [txn]
    region_name         VARCHAR(60)  NOT NULL,                           -- [reference] World Bank region
    PRIMARY KEY (region_id),
    UNIQUE KEY uq_region_name (region_name)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

CREATE TABLE churn_oltp.country (
    country_id          SMALLINT     NOT NULL AUTO_INCREMENT,            -- [txn]
    country_name        VARCHAR(40)  NOT NULL,                           -- [churn] Country (e.g. 'USA', 'UK')
    simplemaps_name     VARCHAR(60)  NULL,                               -- [simplemaps] country (e.g. 'United States')
    iso2                CHAR(2)      NOT NULL,                           -- [simplemaps] iso2
    iso3                CHAR(3)      NOT NULL,                           -- [simplemaps] iso3
    region_id           SMALLINT     NOT NULL,                           -- [reference]
    wb_income_group     VARCHAR(25)  NOT NULL,                           -- [reference] World Bank FY2027
    updated_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
                                     ON UPDATE CURRENT_TIMESTAMP,        -- [txn] income group changes each July
    PRIMARY KEY (country_id),
    UNIQUE KEY uq_country_name (country_name),
    UNIQUE KEY uq_country_iso2 (iso2),
    UNIQUE KEY uq_country_iso3 (iso3),
    CONSTRAINT fk_country_region FOREIGN KEY (region_id) REFERENCES churn_oltp.region (region_id),
    CONSTRAINT ck_country_income CHECK (wb_income_group IN ('Low income', 'Lower middle income',
                                                            'Upper middle income', 'High income'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

CREATE TABLE churn_oltp.city (
    city_id             INT           NOT NULL AUTO_INCREMENT,           -- [txn]
    simplemaps_id       BIGINT        NULL,                              -- [simplemaps] id
    country_id          SMALLINT      NOT NULL,                          -- [churn] Country / [simplemaps] country
    city_name           VARCHAR(80)   NOT NULL,                          -- [churn] City / [simplemaps] city
    city_ascii          VARCHAR(80)   NULL,                              -- [simplemaps] city_ascii
    admin_name          VARCHAR(80)   NULL,                              -- [simplemaps] admin_name (state / province)
    capital             VARCHAR(10)   NULL,                              -- [simplemaps] capital
    lat                 DECIMAL(9,6)  NULL,                              -- [simplemaps] lat
    lng                 DECIMAL(9,6)  NULL,                              -- [simplemaps] lng
    population          BIGINT        NULL,                              -- [simplemaps] population
    updated_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP
                                      ON UPDATE CURRENT_TIMESTAMP,       -- [txn] refreshed with each Simplemaps release
    PRIMARY KEY (city_id),
    UNIQUE KEY uq_city_country_name (country_id, city_name),
    UNIQUE KEY uq_city_simplemaps_id (simplemaps_id),
    CONSTRAINT fk_city_country FOREIGN KEY (country_id) REFERENCES churn_oltp.country (country_id),
    CONSTRAINT ck_city_capital    CHECK (capital IS NULL OR capital IN ('primary', 'admin', 'minor')),
    CONSTRAINT ck_city_lat        CHECK (lat IS NULL OR lat BETWEEN -90 AND 90),
    CONSTRAINT ck_city_lng        CHECK (lng IS NULL OR lng BETWEEN -180 AND 180),
    CONSTRAINT ck_city_population CHECK (population IS NULL OR population > 0)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- =====================================================================
-- 2. CUSTOMERS
-- =====================================================================
CREATE TABLE churn_oltp.customer (
    customer_id         BIGINT       NOT NULL AUTO_INCREMENT,            -- [txn]
    gender              VARCHAR(10)  NULL,                               -- [churn] Gender
    age                 SMALLINT     NULL,                               -- [churn] Age
    membership_years    DECIMAL(4,1) NULL,								 -- [churn] membership_years
    city_id             INT          NOT NULL,                           -- [churn] City
    signup_at           DATETIME     NOT NULL,                           -- [txn] source of Membership_Years, Signup_Quarter
    churned             TINYINT(1)   NOT NULL DEFAULT 0,                 -- [churn] Churned
    churned_at          DATETIME     NULL,                               -- [txn] when the customer was marked as churned
    created_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP, -- [txn]
    updated_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
                                     ON UPDATE CURRENT_TIMESTAMP,        -- [txn]
    PRIMARY KEY (customer_id),
    KEY ix_customer_city (city_id),
    KEY ix_customer_signup (signup_at),
    CONSTRAINT fk_customer_city FOREIGN KEY (city_id) REFERENCES churn_oltp.city (city_id),
    CONSTRAINT ck_customer_gender  CHECK (gender IS NULL OR gender IN ('Male', 'Female', 'Other')),
    CONSTRAINT ck_customer_age     CHECK (age IS NULL OR age BETWEEN 13 AND 100),
    CONSTRAINT ck_customer_tenure  CHECK (membership_years IS NULL OR membership_years >= 0),
    CONSTRAINT ck_customer_churned CHECK (churned IN (0, 1) AND (churned = 1) = (churned_at IS NOT NULL))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- =====================================================================
-- 3. SITE AND APP ACTIVITY
-- =====================================================================
-- One row per login
CREATE TABLE churn_oltp.login_session (
    session_id          BIGINT       NOT NULL AUTO_INCREMENT,            -- [txn]
    customer_id         BIGINT       NOT NULL,                           -- [txn]
    is_mobile_app       TINYINT(1)   NOT NULL DEFAULT 0,                 -- [churn] source of Mobile_App_Usage
    started_at          DATETIME     NOT NULL,                           -- [txn] source of Login_Frequency
    ended_at            DATETIME     NULL,                               -- [txn] source of Session_Duration_Avg
    pages_viewed        SMALLINT     NULL,                               -- [churn] source of Pages_Per_Session
    PRIMARY KEY (session_id),
    KEY ix_session_customer_time (customer_id, started_at),
    CONSTRAINT fk_session_customer FOREIGN KEY (customer_id) REFERENCES churn_oltp.customer (customer_id),
    CONSTRAINT ck_session_times CHECK (ended_at IS NULL OR ended_at >= started_at),
    CONSTRAINT ck_session_pages CHECK (pages_viewed IS NULL OR pages_viewed >= 0)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- =====================================================================
-- 4. CARTS AND WISHLISTS
-- =====================================================================
CREATE TABLE churn_oltp.cart (
    cart_id             BIGINT       NOT NULL AUTO_INCREMENT,            -- [txn]
    customer_id         BIGINT       NOT NULL,                           -- [txn]
    cart_status         VARCHAR(10)  NOT NULL DEFAULT 'open',            -- [txn] source of Cart_Abandonment_Rate
    created_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP, -- [txn]
    status_changed_at   DATETIME     NULL,                               -- [txn] when converted or abandoned
    PRIMARY KEY (cart_id),
    KEY ix_cart_customer (customer_id, created_at),
    CONSTRAINT fk_cart_customer FOREIGN KEY (customer_id) REFERENCES churn_oltp.customer (customer_id),
    CONSTRAINT ck_cart_status CHECK (cart_status IN ('open', 'converted', 'abandoned')),
    CONSTRAINT ck_cart_status_time CHECK ((cart_status = 'open') = (status_changed_at IS NULL))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- One row per item saved; removing an item sets removed_at instead of deleting it
CREATE TABLE churn_oltp.wishlist_item (
    wishlist_item_id    BIGINT       NOT NULL AUTO_INCREMENT,            -- [txn]
    customer_id         BIGINT       NOT NULL,                           -- [txn]
    added_at            DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP, -- [txn] source of Wishlist_Items
    removed_at          DATETIME     NULL,                               -- [txn]
    PRIMARY KEY (wishlist_item_id),
    KEY ix_wishlist_customer (customer_id),
    CONSTRAINT fk_wishlist_customer FOREIGN KEY (customer_id) REFERENCES churn_oltp.customer (customer_id),
    CONSTRAINT ck_wishlist_times CHECK (removed_at IS NULL OR removed_at >= added_at)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- =====================================================================
-- 5. ORDERS, PAYMENTS AND RETURNS
-- =====================================================================
-- Payment methods a customer has saved; source of Payment_Method_Diversity
CREATE TABLE churn_oltp.payment_method (
    payment_method_id   BIGINT       NOT NULL AUTO_INCREMENT,            -- [txn]
    customer_id         BIGINT       NOT NULL,                           -- [txn]
    added_at            DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP, -- [txn]
    removed_at          DATETIME     NULL,                               -- [txn]
    PRIMARY KEY (payment_method_id),
    KEY ix_payment_method_customer (customer_id),
    CONSTRAINT fk_payment_method_customer FOREIGN KEY (customer_id) REFERENCES churn_oltp.customer (customer_id),
    CONSTRAINT ck_payment_method_times CHECK (removed_at IS NULL OR removed_at >= added_at)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- "order" is a reserved word in SQL, hence customer_order
CREATE TABLE churn_oltp.customer_order (
    order_id            BIGINT        NOT NULL AUTO_INCREMENT,           -- [txn]
    customer_id         BIGINT        NOT NULL,                          -- [txn]
    cart_id             BIGINT        NULL,                              -- [txn] the cart that was checked out
    payment_method_id   BIGINT        NOT NULL,                          -- [txn] method used
    order_value         DECIMAL(12,2) NOT NULL,                          -- [churn] source of Average_Order_Value,
                                                                         --   Lifetime_Value
    discount_used       TINYINT(1)    NOT NULL DEFAULT 0,                -- [churn] source of Discount_Usage_Rate
    order_status        VARCHAR(10)   NOT NULL DEFAULT 'placed',         -- [txn]
    ordered_at          DATETIME      NOT NULL,                          -- [txn] source of Total_Purchases,
                                                                         --   Days_Since_Last_Purchase
    updated_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP
                                      ON UPDATE CURRENT_TIMESTAMP,       -- [txn]
    PRIMARY KEY (order_id),
    UNIQUE KEY uq_order_cart (cart_id),
    KEY ix_order_customer_time (customer_id, ordered_at),
    KEY ix_order_payment_method (payment_method_id),
    CONSTRAINT fk_order_customer       FOREIGN KEY (customer_id)       REFERENCES churn_oltp.customer (customer_id),
    CONSTRAINT fk_order_cart           FOREIGN KEY (cart_id)           REFERENCES churn_oltp.cart (cart_id),
    CONSTRAINT fk_order_payment_method FOREIGN KEY (payment_method_id) REFERENCES churn_oltp.payment_method (payment_method_id),
    CONSTRAINT ck_order_value    CHECK (order_value > 0),
    CONSTRAINT ck_order_discount CHECK (discount_used IN (0, 1)),
    CONSTRAINT ck_order_status   CHECK (order_status IN ('placed', 'completed', 'cancelled'))
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- One row per returned order; source of Returns_Rate
CREATE TABLE churn_oltp.order_return (
    return_id           BIGINT       NOT NULL AUTO_INCREMENT,            -- [txn]
    order_id            BIGINT       NOT NULL,                           -- [txn]
    returned_at         DATETIME     NOT NULL,                           -- [txn]
    PRIMARY KEY (return_id),
    UNIQUE KEY uq_return_order (order_id),
    CONSTRAINT fk_return_order FOREIGN KEY (order_id) REFERENCES churn_oltp.customer_order (order_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- Store credit as a ledger: the balance is the SUM of entries, never a stored column
CREATE TABLE churn_oltp.store_credit_ledger (
    ledger_entry_id     BIGINT        NOT NULL AUTO_INCREMENT,           -- [txn]
    customer_id         BIGINT        NOT NULL,                          -- [txn]
    amount              DECIMAL(12,2) NOT NULL,                          -- [churn] source of Credit_Balance
                                                                         --   (+ credit added, - credit used)
    order_id            BIGINT        NULL,                              -- [txn] order the credit was used on, if any
    created_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,-- [txn]
    PRIMARY KEY (ledger_entry_id),
    KEY ix_ledger_customer (customer_id, created_at),
    CONSTRAINT fk_ledger_customer FOREIGN KEY (customer_id) REFERENCES churn_oltp.customer (customer_id),
    CONSTRAINT fk_ledger_order    FOREIGN KEY (order_id)    REFERENCES churn_oltp.customer_order (order_id),
    CONSTRAINT ck_ledger_amount CHECK (amount <> 0)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- =====================================================================
-- 6. MARKETING, SUPPORT, REVIEWS, SOCIAL
-- =====================================================================
-- One row per marketing email sent; source of Email_Open_Rate
CREATE TABLE churn_oltp.email_message (
    message_id          BIGINT       NOT NULL AUTO_INCREMENT,            -- [txn]
    customer_id         BIGINT       NOT NULL,                           -- [txn]
    sent_at             DATETIME     NOT NULL,                           -- [txn]
    opened_at           DATETIME     NULL,                               -- [txn] NULL = not opened
    PRIMARY KEY (message_id),
    KEY ix_message_customer (customer_id, sent_at),
    CONSTRAINT fk_message_customer FOREIGN KEY (customer_id) REFERENCES churn_oltp.customer (customer_id),
    CONSTRAINT ck_message_open CHECK (opened_at IS NULL OR opened_at >= sent_at)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- One row per call to customer service; source of Customer_Service_Calls
CREATE TABLE churn_oltp.support_call (
    call_id             BIGINT       NOT NULL AUTO_INCREMENT,            -- [txn]
    customer_id         BIGINT       NOT NULL,                           -- [txn]
    order_id            BIGINT       NULL,                               -- [txn] order the call was about, if any
    called_at           DATETIME     NOT NULL,                           -- [txn]
    PRIMARY KEY (call_id),
    KEY ix_call_customer (customer_id, called_at),
    CONSTRAINT fk_call_customer FOREIGN KEY (customer_id) REFERENCES churn_oltp.customer (customer_id),
    CONSTRAINT fk_call_order    FOREIGN KEY (order_id)    REFERENCES churn_oltp.customer_order (order_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- One row per review written; source of Product_Reviews_Written
CREATE TABLE churn_oltp.product_review (
    review_id           BIGINT       NOT NULL AUTO_INCREMENT,            -- [txn]
    customer_id         BIGINT       NOT NULL,                           -- [txn]
    order_id            BIGINT       NULL,                               -- [txn] purchase being reviewed, if known
    written_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP, -- [txn]
    PRIMARY KEY (review_id),
    KEY ix_review_customer (customer_id, written_at),
    CONSTRAINT fk_review_customer FOREIGN KEY (customer_id) REFERENCES churn_oltp.customer (customer_id),
    CONSTRAINT fk_review_order    FOREIGN KEY (order_id)    REFERENCES churn_oltp.customer_order (order_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- History of the engagement score; the latest row is the current value
CREATE TABLE churn_oltp.social_engagement_score (
    score_id            BIGINT       NOT NULL AUTO_INCREMENT,            -- [txn]
    customer_id         BIGINT       NOT NULL,                           -- [txn]
    engagement_score    DECIMAL(5,1) NOT NULL,                           -- [churn] Social_Media_Engagement_Score
    recorded_at         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP, -- [txn]
    PRIMARY KEY (score_id),
    UNIQUE KEY uq_score_customer_time (customer_id, recorded_at),
    CONSTRAINT fk_score_customer FOREIGN KEY (customer_id) REFERENCES churn_oltp.customer (customer_id),
    CONSTRAINT ck_score_range CHECK (engagement_score BETWEEN 0 AND 100)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- =====================================================================
-- HOW EACH CHURN-DATASET COLUMN IS DERIVED FROM THIS SCHEMA
-- (calculated in an ETL / warehouse load for a snapshot date, never stored)
--
--  Age                           customer.age
--  Gender                        customer.gender
--  Country, City                 customer.city_id -> city -> country.country_name
--  Membership_Years             customer.membership_years
--  Signup_Quarter                QUARTER(customer.signup_at)
--  Login_Frequency               COUNT(login_session) per month
--  Session_Duration_Avg          AVG(login_session.ended_at - started_at), minutes
--  Pages_Per_Session             AVG(login_session.pages_viewed)
--  Mobile_App_Usage              time in login_session WHERE is_mobile_app = 1
--  Cart_Abandonment_Rate         carts with cart_status = 'abandoned' / closed carts, %
--  Wishlist_Items                COUNT(wishlist_item) WHERE removed_at IS NULL
--  Total_Purchases               COUNT(customer_order) excluding 'cancelled'
--  Average_Order_Value           AVG(customer_order.order_value)
--  Days_Since_Last_Purchase      snapshot date - MAX(customer_order.ordered_at)
--  Discount_Usage_Rate           orders with discount_used = 1 / all orders, %
--  Returns_Rate                  COUNT(order_return) / COUNT(customer_order), %
--  Email_Open_Rate               email_message with opened_at / all email_message, %
--  Customer_Service_Calls        COUNT(support_call)
--  Product_Reviews_Written       COUNT(product_review)
--  Social_Media_Engagement_Score latest social_engagement_score.engagement_score
--  Payment_Method_Diversity      COUNT(DISTINCT customer_order.payment_method_id)
--  Lifetime_Value                SUM(customer_order.order_value) excluding 'cancelled'
--  Credit_Balance                SUM(store_credit_ledger.amount)
--  Churned                       customer.churned
--
--  Simplemaps columns (city, city_ascii, lat, lng, country, iso2, iso3,
--  admin_name, capital, population, id) map one-to-one to city and country.
-- =====================================================================

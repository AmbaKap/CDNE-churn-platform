# Cleaning summary

Generated (UTC): 2026-12-03T00:11:56+00:00

## 1. Churn dataset

Source `ecommerce_customer_churn_dataset.csv`: 50,000 rows in, 50,000 rows out. Churn rate after cleaning: 28.9%.

| # | Step | Rows affected | Action |
|---|---|---|---|
| 1 | Schema check | 0 | All 25 expected columns present; renamed to snake_case |
| 2 | Trim whitespace in text columns | 0 | Leading/trailing spaces removed |
| 3 | Domain validation | 0 | Rows with invalid categorical values removed |
| 4 | Exact duplicate rows | 0 | Removed |
| 5 | Customer ID | 50,000 | Generated C000001..C050000 in file order |
| 6 | Implausible age | 50 | Set to NULL outside 13-100; dq_age_flag = 1 for these and missing ages |
| 7 | Percent / score range 0-100 | 237 | Clipped to [0, 100]; dq_rate_clipped_flag = 1 |
| 8 | Negative total_purchases | 40 | Set to NULL; dq_purchases_invalid_flag = 1 |
| 9 | Negative values in non-negative measures | 0 | Set to NULL |
| 10 | Round to storage precision | 225 | Rounded to the DECIMAL scale of the MySQL column (removes float artefacts) |
| 11 | Required (NOT NULL) columns | 0 | Verified complete |

Step details:

- **Schema check**: `{"unexpected_columns_dropped": []}`
- **Domain validation**: `{"gender_not_in_domain": 0, "country_not_supported": 0, "signup_quarter_invalid": 0, "churned_not_0_1": 0, "city_missing": 0, "city_in_multiple_countries": 0}`
- **Implausible age**: `{"below_13": 30, "above_100": 20, "already_missing": 2495}`
- **Percent / score range 0-100**: `{"cart_abandonment_rate": {"above_100": 30, "below_0": 0}, "discount_usage_rate": {"above_100": 207, "below_0": 0}, "returns_rate": {"above_100": 0, "below_0": 0}, "email_open_rate": {"above_100": 0, "below_0": 0}, "social_media_engagement_score": {"above_100": 0, "below_0": 0}}`
- **Negative total_purchases**: `{"non_integer_values_left_unchanged": 11241}`
- **Round to storage precision**: `{"membership_years": 100, "session_duration_avg": 0, "pages_per_session": 0, "cart_abandonment_rate": 0, "total_purchases": 0, "average_order_value": 25, "discount_usage_rate": 0, "returns_rate": 100, "email_open_rate": 0, "social_media_engagement_score": 0, "mobile_app_usage": 0, "lifetime_value": 0, "credit_balance": 0}`
- **Required (NOT NULL) columns**: `{"columns": ["gender", "country", "city", "membership_years", "login_frequency", "cart_abandonment_rate", "average_order_value", "lifetime_value", "churned", "signup_quarter"]}`

Missing values kept as NULL (not imputed, so imputation can be fitted on training data only):

| Column | Missing |
|---|---|
| age | 2,545 |
| session_duration_avg | 3,399 |
| pages_per_session | 3,000 |
| wishlist_items | 4,000 |
| total_purchases | 40 |
| days_since_last_purchase | 3,000 |
| discount_usage_rate | 3,500 |
| returns_rate | 4,491 |
| email_open_rate | 2,528 |
| customer_service_calls | 168 |
| product_reviews_written | 3,500 |
| social_media_engagement_score | 6,000 |
| mobile_app_usage | 5,000 |
| payment_method_diversity | 2,500 |
| credit_balance | 5,500 |

Extreme outliers (beyond 3 x IQR) reported but kept unchanged:

| Column | Rows |
|---|---|
| total_purchases | 108 |
| average_order_value | 78 |
| returns_rate | 127 |
| lifetime_value | 202 |
| wishlist_items | 17 |
| days_since_last_purchase | 465 |
| customer_service_calls | 19 |
| product_reviews_written | 36 |

## 2. City population (Simplemaps)

Source `worldcities.csv`: 50,250 rows in. Matched 40 of 40 cities.

| # | Step | Rows affected | Action |
|---|---|---|---|
| 1 | Filter to 8 source countries | 19,173 | Kept rows whose iso2 is one of the source countries |
| 2 | Population validity | 126 | Non-numeric or non-positive population treated as missing |
| 3 | Match source cities | 40 | Matched on country + accent-insensitive city name or alias; kept the most populous candidate |

## 3. Country reference (World Bank income classification)

Source `wb_country_income.csv`: 8 rows in, 8 countries out, retrieved 2026-12-03T00:11:48+00:00 UTC.

| # | Step | Rows affected | Action |
|---|---|---|---|
| 1 | Duplicate countries | 0 | Kept the last row per ISO3 code |
| 2 | Map to source countries | 8 | Matched the 8 churn-dataset countries by ISO3; region and income group both taken from the World Bank |

| Country | World Bank region | Income group |
|---|---|---|
| Australia | East Asia & Pacific | High income |
| Canada | North America | High income |
| France | Europe & Central Asia | High income |
| Germany | Europe & Central Asia | High income |
| India | South Asia | Lower middle income |
| Japan | East Asia & Pacific | High income |
| UK | Europe & Central Asia | High income |
| USA | North America | High income |

# Exploratory data analysis

Generated (UTC) 2026-12-03 00:11 by `Scripts/eda.py` on the raw input files, before cleaning.

## Key observations

- Overall churn rate is 28.9%.
- Features most associated with **more** churn: `customer_service_calls` (r = +0.29), `cart_abandonment_rate` (r = +0.28), `days_since_last_purchase` (r = +0.15).
- Features most associated with **less** churn: `pages_per_session` (r = -0.23), `session_duration_avg` (r = -0.23), `mobile_app_usage` (r = -0.22).
- Churn by country ranges only from 27.3% (France) to 29.9% (Australia), so geography alone explains little.
- 14 columns have missing values (up to 12.0%); 327 values break a plausibility rule and will be fixed by cleaning, and 11,241 more are reported only (see section 5).
- Strongest feature pair: `session_duration_avg` / `pages_per_session` (r = +0.76).

## 1. Churn dataset overview

File `ecommerce_customer_churn_dataset.csv`: **50,000 rows x 25 columns**, 10.9 MB in memory. Exact duplicate rows: **0**. Columns: 20 numeric features, 4 categorical, 1 target (`churned`).

| column | dtype | distinct_values | example |
|---|---|---|---|
| age | float64 | 62 | 43.00 |
| gender | str | 3 | Male |
| country | str | 8 | France |
| city | str | 40 | Marseille |
| membership_years | float64 | 200 | 2.90 |
| login_frequency | float64 | 46 | 14.00 |
| session_duration_avg | float64 | 658 | 27.40 |
| pages_per_session | float64 | 224 | 6.00 |
| cart_abandonment_rate | float64 | 1,000 | 50.60 |
| wishlist_items | float64 | 25 | 3.00 |
| total_purchases | float64 | 150 | 9.00 |
| average_order_value | float64 | 16,407 | 94.72 |
| days_since_last_purchase | float64 | 235 | 34.00 |
| discount_usage_rate | float64 | 1,754 | 46.40 |
| returns_rate | float64 | 394 | 2.00 |
| email_open_rate | float64 | 720 | 17.90 |
| customer_service_calls | float64 | 21 | 9.00 |
| product_reviews_written | float64 | 18 | 4.00 |
| social_media_engagement_score | float64 | 972 | 16.30 |
| mobile_app_usage | float64 | 540 | 20.80 |
| payment_method_diversity | float64 | 5 | 1.00 |
| lifetime_value | float64 | 45,447 | 953.33 |
| credit_balance | float64 | 5,234 | 2,278.00 |
| churned | int64 | 2 | 0 |
| signup_quarter | str | 4 | Q1 |

## 2. Target: churn

Overall churn rate **28.9%** (14,450 churned, 35,550 retained). The classes are imbalanced roughly 7:3, so accuracy alone is a weak model metric; prefer ROC-AUC, PR-AUC or recall at a fixed precision.

![Target distribution](figures/target_distribution.png)

## 3. Missing values

14 of 25 columns have missing values; 32,017 rows (64.0%) have at least one. If the churn rate when a value is missing differs from 28.9%, missingness itself is informative and worth a missing-indicator feature.

![Missing values](figures/missing_values.png)

| column | missing | missing_pct | churn_rate_when_missing_pct |
|---|---|---|---|
| social_media_engagement_score | 6,000 | 12.00 | 29.68 |
| credit_balance | 5,500 | 11.00 | 29.45 |
| mobile_app_usage | 5,000 | 10.00 | 28.74 |
| returns_rate | 4,491 | 8.98 | 29.88 |
| wishlist_items | 4,000 | 8.00 | 28.95 |
| product_reviews_written | 3,500 | 7.00 | 30.03 |
| discount_usage_rate | 3,500 | 7.00 | 26.29 |
| session_duration_avg | 3,399 | 6.80 | 41.13 |
| pages_per_session | 3,000 | 6.00 | 27.93 |
| days_since_last_purchase | 3,000 | 6.00 | 29.47 |
| email_open_rate | 2,528 | 5.06 | 40.66 |
| payment_method_diversity | 2,500 | 5.00 | 27.88 |
| age | 2,495 | 4.99 | 25.29 |
| customer_service_calls | 168 | 0.34 | 35.71 |

## 4. Numeric features

Summary statistics on the raw values. Large gaps between the 99th percentile and the maximum, or |skew| > 1, point to outliers or long tails.

| feature | count | mean | std | min | 1% | 25% | 50% | 75% | 99% | max | skew |
|---|---|---|---|---|---|---|---|---|---|---|---|
| age | 47,505.00 | 37.80 | 11.83 | 5.00 | 18.00 | 29.00 | 38.00 | 46.00 | 66.00 | 200.00 | 0.95 |
| membership_years | 50,000.00 | 2.98 | 2.06 | 0.10 | 0.20 | 1.40 | 2.50 | 4.00 | 10.00 | 10.00 | 1.14 |
| login_frequency | 50,000.00 | 11.62 | 7.81 | 0.00 | 0.00 | 6.00 | 11.00 | 17.00 | 32.00 | 46.00 | 0.51 |
| session_duration_avg | 46,601.00 | 27.66 | 10.87 | 1.00 | 6.50 | 19.70 | 26.80 | 34.70 | 55.30 | 75.60 | 0.40 |
| pages_per_session | 47,000.00 | 8.74 | 3.78 | 1.00 | 1.20 | 6.00 | 8.40 | 11.20 | 18.30 | 24.10 | 0.39 |
| cart_abandonment_rate | 50,000.00 | 57.08 | 16.28 | 0.00 | 16.50 | 46.40 | 58.10 | 68.70 | 90.80 | 143.74 | -0.26 |
| wishlist_items | 46,000.00 | 4.30 | 3.19 | 0.00 | 0.00 | 2.00 | 4.00 | 6.00 | 14.00 | 28.00 | 0.94 |
| total_purchases | 50,000.00 | 13.11 | 7.02 | -13.00 | 2.00 | 8.00 | 12.00 | 17.00 | 31.20 | 128.70 | 2.69 |
| average_order_value | 50,000.00 | 123.12 | 175.57 | 26.38 | 45.29 | 87.05 | 112.97 | 144.44 | 252.30 | 9,666.38 | 42.36 |
| days_since_last_purchase | 47,000.00 | 29.79 | 29.70 | 0.00 | 0.00 | 9.00 | 21.00 | 41.00 | 137.00 | 287.00 | 1.99 |
| discount_usage_rate | 46,500.00 | 42.00 | 21.37 | 0.24 | 4.60 | 25.30 | 40.20 | 57.00 | 93.60 | 116.64 | 0.37 |
| returns_rate | 45,509.00 | 6.68 | 6.14 | 0.00 | 0.30 | 2.90 | 5.40 | 9.10 | 21.90 | 99.62 | 5.88 |
| email_open_rate | 47,472.00 | 20.94 | 14.25 | 0.00 | 0.00 | 9.90 | 19.70 | 30.40 | 57.40 | 91.70 | 0.49 |
| customer_service_calls | 49,832.00 | 5.68 | 2.68 | 0.00 | 1.00 | 4.00 | 5.00 | 7.00 | 13.00 | 21.00 | 0.44 |
| product_reviews_written | 46,500.00 | 2.85 | 2.33 | 0.00 | 0.00 | 1.00 | 2.00 | 4.00 | 10.00 | 21.00 | 1.04 |
| social_media_engagement_score | 44,000.00 | 29.36 | 20.57 | 0.00 | 0.00 | 13.20 | 27.60 | 43.10 | 82.80 | 100.00 | 0.50 |
| mobile_app_usage | 45,000.00 | 19.37 | 9.42 | 0.00 | 0.50 | 12.50 | 18.60 | 25.50 | 43.40 | 61.90 | 0.40 |
| payment_method_diversity | 47,500.00 | 2.35 | 1.11 | 1.00 | 1.00 | 2.00 | 2.00 | 3.00 | 5.00 | 5.00 | 0.61 |
| lifetime_value | 50,000.00 | 1,440.63 | 907.25 | 0.00 | 200.77 | 789.82 | 1,243.41 | 1,874.00 | 4,420.20 | 8,987.24 | 1.45 |
| credit_balance | 44,500.00 | 1,966.23 | 1,225.07 | 0.00 | 0.00 | 1,049.00 | 1,896.00 | 2,791.00 | 5,054.02 | 7,197.00 | 0.38 |

## 5. Data-quality checks

Values that break the plausibility rules applied by `Scripts/clean_datasets.py`:

| check | rows | handling in clean_datasets.py |
|---|---|---|
| age below 13 | 30 | set to NULL |
| age above 100 | 20 | set to NULL |
| cart_abandonment_rate above 100 | 30 | clipped to 100 |
| discount_usage_rate above 100 | 207 | clipped to 100 |
| total_purchases below 0 | 40 | set to NULL |
| total_purchases not a whole number | 11,241 | reported only |

## 6. Outliers (IQR rule)

Counts of values beyond 1.5x and 3x the interquartile range. These are flagged, not removed; tree-based models are robust to them, linear models may need capping or a log transform.

| feature | outliers_1.5xIQR | extreme_3xIQR |
|---|---|---|
| payment_method_diversity | 2,439 | 0 |
| days_since_last_purchase | 2,313 | 465 |
| lifetime_value | 1,684 | 202 |
| membership_years | 1,581 | 0 |
| returns_rate | 1,204 | 127 |
| customer_service_calls | 1,185 | 19 |
| product_reviews_written | 1,090 | 36 |
| average_order_value | 1,005 | 78 |
| wishlist_items | 858 | 17 |
| total_purchases | 628 | 108 |
| cart_abandonment_rate | 323 | 4 |
| login_frequency | 309 | 0 |
| session_duration_avg | 300 | 0 |
| pages_per_session | 275 | 0 |
| mobile_app_usage | 270 | 0 |
| email_open_rate | 238 | 0 |
| social_media_engagement_score | 233 | 0 |
| credit_balance | 209 | 0 |
| age | 126 | 20 |
| discount_usage_rate | 101 | 0 |

## 7. Categorical features vs churn

![Churn by category](figures/churn_by_category.png)

**gender**

| gender | customers | churned | churn_rate_pct | share_pct |
|---|---|---|---|---|
| Other | 937 | 293 | 31.27 | 1.87 |
| Female | 25,116 | 7,277 | 28.97 | 50.23 |
| Male | 23,947 | 6,880 | 28.73 | 47.89 |

**signup_quarter**

| signup_quarter | customers | churned | churn_rate_pct | share_pct |
|---|---|---|---|---|
| Q2 | 12,521 | 3,715 | 29.67 | 25.04 |
| Q1 | 12,453 | 3,651 | 29.32 | 24.91 |
| Q3 | 12,558 | 3,570 | 28.43 | 25.12 |
| Q4 | 12,468 | 3,514 | 28.18 | 24.94 |

**country**

| country | customers | churned | churn_rate_pct | share_pct |
|---|---|---|---|---|
| Australia | 4,061 | 1,214 | 29.89 | 8.12 |
| Canada | 6,023 | 1,768 | 29.35 | 12.05 |
| USA | 17,384 | 5,056 | 29.08 | 34.77 |
| India | 3,512 | 1,019 | 29.01 | 7.02 |
| Germany | 4,925 | 1,420 | 28.83 | 9.85 |
| UK | 7,534 | 2,169 | 28.79 | 15.07 |
| Japan | 2,548 | 709 | 27.83 | 5.10 |
| France | 4,013 | 1,095 | 27.29 | 8.03 |

**city**: 40 cities, churn rate from 25.3% to 31.8% (spread 6.5 points). Smaller cities have fewer customers, so part of the spread is sampling noise.

![Churn by city](figures/churn_by_city.png)

## 8. Numeric features vs churn

Positive correlation = higher values go with more churn. The standardised mean difference (churned minus retained, in pooled standard deviations) is a scale-free effect size: about 0.2 is small, 0.5 medium, 0.8 large. These are one-feature-at-a-time associations, not causal effects.

![Feature association](figures/feature_churn_association.png)

| feature | mean_retained | mean_churned | median_retained | median_churned | std_mean_diff | corr_with_churn |
|---|---|---|---|---|---|---|
| customer_service_calls | 5.19 | 6.90 | 5.00 | 7.00 | 0.67 | 0.29 |
| cart_abandonment_rate | 54.19 | 64.18 | 55.50 | 66.60 | 0.62 | 0.28 |
| pages_per_session | 9.30 | 7.37 | 9.00 | 6.90 | -0.52 | -0.23 |
| session_duration_avg | 29.21 | 23.69 | 28.20 | 22.00 | -0.52 | -0.23 |
| mobile_app_usage | 20.71 | 16.08 | 20.00 | 14.70 | -0.50 | -0.22 |
| email_open_rate | 22.93 | 15.89 | 21.90 | 13.40 | -0.51 | -0.22 |
| login_frequency | 12.64 | 9.12 | 12.00 | 8.00 | -0.46 | -0.20 |
| wishlist_items | 4.70 | 3.31 | 4.00 | 3.00 | -0.45 | -0.20 |
| social_media_engagement_score | 31.87 | 23.16 | 30.50 | 19.90 | -0.43 | -0.19 |
| product_reviews_written | 3.12 | 2.19 | 3.00 | 2.00 | -0.41 | -0.18 |
| total_purchases | 13.83 | 11.35 | 13.00 | 10.00 | -0.36 | -0.16 |
| credit_balance | 2,088.59 | 1,664.20 | 2,028.00 | 1,558.00 | -0.35 | -0.16 |
| days_since_last_purchase | 26.89 | 36.94 | 19.00 | 26.00 | 0.32 | 0.15 |
| age | 38.58 | 35.90 | 38.00 | 36.00 | -0.22 | -0.10 |
| discount_usage_rate | 43.05 | 39.42 | 41.60 | 36.40 | -0.17 | -0.08 |
| returns_rate | 6.47 | 7.20 | 5.20 | 6.00 | 0.12 | 0.05 |
| average_order_value | 118.38 | 134.76 | 108.94 | 124.40 | 0.09 | 0.04 |
| lifetime_value | 1,446.81 | 1,425.42 | 1,266.79 | 1,132.73 | -0.02 | -0.01 |
| payment_method_diversity | 2.35 | 2.36 | 2.00 | 2.00 | 0.01 | 0.00 |
| membership_years | 2.98 | 2.98 | 2.50 | 2.50 | -0.00 | -0.00 |

Distributions by churn status (density, clipped to the 1st-99th percentile for display):

![Distributions](figures/distributions_by_churn.png)

Churn rate across deciles of the six most associated features. A curved or U-shaped line means the relationship is non-linear, which a correlation coefficient understates.

![Churn by decile](figures/churn_rate_by_decile.png)

## 9. Correlation between features

Highly correlated feature pairs (|r| > 0.7) carry overlapping information; consider keeping one of each pair for linear models.

![Correlation matrix](figures/correlation_matrix.png)

Ten strongest pairs:

| feature_a | feature_b | corr |
|---|---|---|
| session_duration_avg | pages_per_session | 0.76 |
| session_duration_avg | mobile_app_usage | 0.76 |
| pages_per_session | mobile_app_usage | 0.72 |
| login_frequency | session_duration_avg | 0.70 |
| session_duration_avg | cart_abandonment_rate | -0.70 |
| login_frequency | pages_per_session | 0.68 |
| login_frequency | mobile_app_usage | 0.67 |
| session_duration_avg | wishlist_items | 0.67 |
| cart_abandonment_rate | mobile_app_usage | -0.67 |
| session_duration_avg | email_open_rate | 0.67 |

## 10. Simplemaps world cities

File `worldcities.csv`: **50,250 rows x 11 columns**.

| column | dtype | missing | missing_pct |
|---|---|---|---|
| city | str | 0 | 0.00 |
| city_ascii | str | 2 | 0.00 |
| lat | float64 | 0 | 0.00 |
| lng | float64 | 0 | 0.00 |
| country | str | 0 | 0.00 |
| iso2 | str | 36 | 0.07 |
| iso3 | str | 0 | 0.00 |
| admin_name | str | 178 | 0.35 |
| capital | str | 34,059 | 67.78 |
| population | float64 | 424 | 0.84 |
| id | int64 | 0 | 0.00 |

Rows in the 8 source countries: **19,173**, of which 125 have no population and 1 have a non-positive population.

City names that appear more than once within the same country: **1,002** (the cleaning step keeps the most populous).

Coverage of the 40 cities in the churn dataset: **40 matched** with a population.

| country | city | city_population |
|---|---|---|
| Japan | Tokyo | 39,105,000 |
| India | Mumbai | 24,973,000 |
| USA | New York | 19,268,388 |
| India | Delhi | 16,349,831 |
| Japan | Osaka | 15,126,000 |
| India | Chennai | 12,395,000 |
| USA | Los Angeles | 11,984,083 |
| UK | London | 11,262,000 |
| France | Paris | 11,060,000 |
| India | Bangalore | 10,456,000 |
| Japan | Nagoya | 9,197,000 |
| USA | Chicago | 8,609,571 |
| India | Hyderabad | 7,677,018 |
| USA | Houston | 6,227,666 |
| Canada | Toronto | 5,647,656 |
| Australia | Sydney | 5,450,496 |
| Australia | Melbourne | 5,350,705 |
| Germany | Berlin | 4,679,500 |
| USA | Phoenix | 4,121,103 |
| Japan | Yokohama | 3,757,630 |
| Canada | Montreal | 3,675,219 |
| Germany | Cologne | 3,500,000 |
| Australia | Brisbane | 2,706,966 |
| Germany | Munich | 2,606,021 |
| UK | Birmingham | 2,590,363 |
| Germany | Hamburg | 2,496,600 |
| Canada | Vancouver | 2,426,160 |
| Germany | Frankfurt | 2,319,029 |
| Australia | Perth | 2,141,834 |
| France | Lyon | 1,716,050 |
| France | Marseille | 1,635,154 |
| Japan | Kyoto | 1,431,419 |
| Australia | Adelaide | 1,387,290 |
| Canada | Calgary | 1,306,784 |
| France | Toulouse | 1,081,726 |
| Canada | Ottawa | 1,068,821 |
| France | Nice | 944,321 |
| UK | Glasgow | 626,410 |
| UK | Manchester | 547,627 |
| UK | Leeds | 536,280 |


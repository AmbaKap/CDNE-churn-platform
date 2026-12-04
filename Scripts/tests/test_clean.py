import pandas as pd
import pytest

import clean_datasets as cd


def churn_rows(n=12):
    countries = list(cd.COUNTRY_ISO2)
    rows = []
    for i in range(n):
        rows.append({
            "Age": 30 + i, "Gender": ["Male", "Female", "Other"][i % 3],
            "Country": countries[i % len(countries)], "City": f"City{i % len(countries)}",
            "Membership_Years": 1.5, "Login_Frequency": 10, "Session_Duration_Avg": 25.0,
            "Pages_Per_Session": 7.0, "Cart_Abandonment_Rate": 50.0, "Wishlist_Items": 3,
            "Total_Purchases": 12.0, "Average_Order_Value": 100.0,
            "Days_Since_Last_Purchase": 20, "Discount_Usage_Rate": 30.0, "Returns_Rate": 5.0,
            "Email_Open_Rate": 20.0, "Customer_Service_Calls": 2,
            "Product_Reviews_Written": 1, "Social_Media_Engagement_Score": 40.0,
            "Mobile_App_Usage": 15.0, "Payment_Method_Diversity": 2, "Lifetime_Value": 1200.0,
            "Credit_Balance": 1500.0, "Churned": i % 2, "Signup_Quarter": "Q1",
        })
    return rows


def test_clean_churn_applies_rules(tmp_path):
    rows = churn_rows()
    rows[0]["Age"] = 200                       # implausible -> NULL + flag
    rows[1]["Cart_Abandonment_Rate"] = 130.0   # clipped to 100 + flag
    rows[2]["Total_Purchases"] = -3.0          # negative -> NULL + flag
    rows[3]["Gender"] = "Unknown"              # invalid domain -> row removed
    path = tmp_path / "churn.csv"
    pd.DataFrame(rows).to_csv(path, index=False)

    df, rep = cd.clean_churn(path)
    assert rep["rows_in"] == 12 and rep["rows_out"] == 11
    assert list(df.columns) == cd.STG_CUSTOMER_ORDER
    first = df.iloc[0]
    assert pd.isna(first["age"]) and first["dq_age_flag"] == 1
    assert df.iloc[1]["cart_abandonment_rate"] == 100 and df.iloc[1]["dq_rate_clipped_flag"] == 1
    assert pd.isna(df.iloc[2]["total_purchases"]) and df.iloc[2]["dq_purchases_invalid_flag"] == 1
    assert df["customer_id"].is_unique


def test_clean_churn_missing_column_fails(tmp_path):
    path = tmp_path / "bad.csv"
    pd.DataFrame(churn_rows()).drop(columns=["Churned"]).to_csv(path, index=False)
    with pytest.raises(ValueError, match="missing expected columns"):
        cd.clean_churn(path)


def test_country_reference_maps_all_countries(tmp_path):
    wb = pd.DataFrame({"iso3": list(cd.COUNTRY_ISO3.values()),
                       "income_group": ["High income"] * 7 + ["Lower middle income"],
                       "wb_region": ["North America"] * 8})
    path = tmp_path / "wb.csv"
    wb.to_csv(path, index=False)
    out, rep = cd.clean_country_reference(path)
    assert len(out) == 8 and set(out.columns) == {"country", "region", "wb_income_group"}
    assert out.set_index("country").loc["USA", "region"] == "North America"


def test_country_reference_missing_country_fails(tmp_path):
    wb = pd.DataFrame({"iso3": ["USA"], "income_group": ["High income"],
                       "wb_region": ["North America"]})
    path = tmp_path / "wb.csv"
    wb.to_csv(path, index=False)
    with pytest.raises(ValueError, match="missing"):
        cd.clean_country_reference(path)

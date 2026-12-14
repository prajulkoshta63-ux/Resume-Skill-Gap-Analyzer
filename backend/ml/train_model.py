import pandas as pd

from sklearn.model_selection import train_test_split
from sklearn.linear_model import LinearRegression
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score

import joblib


# --------------------------------------------------
# File Paths
# --------------------------------------------------
DATASET_PATH = "ml/dataset.csv"
MODEL_PATH = "ml/model.pkl"


# --------------------------------------------------
# Load Dataset
# --------------------------------------------------

data = pd.read_csv(DATASET_PATH)

print("Dataset loaded successfully")
print("Total rows:", len(data))


# --------------------------------------------------
# Features and Target
# --------------------------------------------------

X = data[
    [
        "skill_match",
        "text_similarity",
        "resume_length",
        "jd_length"
    ]
]

y = data["match_score"]


# --------------------------------------------------
# Train-Test Split
# --------------------------------------------------

X_train, X_test, y_train, y_test = train_test_split(
    X,
    y,
    test_size=0.20,
    random_state=42
)

print("Training rows:", len(X_train))
print("Testing rows:", len(X_test))


# ==================================================
# MODEL 1 — LINEAR REGRESSION
# ==================================================

linear_model = LinearRegression()

linear_model.fit(
    X_train,
    y_train
)

linear_predictions = linear_model.predict(X_test)

linear_mae = mean_absolute_error(
    y_test,
    linear_predictions
)

linear_r2 = r2_score(
    y_test,
    linear_predictions
)


print()
print("Linear Regression")
print("-------------------------")
print("Mean Absolute Error:",
      round(linear_mae, 2))
print("R2 Score:",
      round(linear_r2, 4))


# ==================================================
# MODEL 2 — RANDOM FOREST REGRESSION
# ==================================================

random_forest_model = RandomForestRegressor(
    n_estimators=100,
    random_state=42
)

random_forest_model.fit(
    X_train,
    y_train
)

rf_predictions = random_forest_model.predict(X_test)

rf_mae = mean_absolute_error(
    y_test,
    rf_predictions
)

rf_r2 = r2_score(
    y_test,
    rf_predictions
)


print()
print("Random Forest Regression")
print("-------------------------")
print("Mean Absolute Error:",
      round(rf_mae, 2))
print("R2 Score:",
      round(rf_r2, 4))


# ==================================================
# MODEL COMPARISON
# ==================================================

print()
print("Model Comparison")
print("=========================")

print(
    "Linear Regression ->",
    "MAE:", round(linear_mae, 2),
    "| R2:", round(linear_r2, 4)
)

print(
    "Random Forest ->",
    "MAE:", round(rf_mae, 2),
    "| R2:", round(rf_r2, 4)
)


# ==================================================
# SAVE LINEAR REGRESSION MODEL
# ==================================================

joblib.dump(
    linear_model,
    MODEL_PATH
)


print()
print("Linear Regression model saved successfully:")
print(MODEL_PATH)
print()
print("Feature Coefficients")
print("=========================")

for feature, coefficient in zip(
    X.columns,
    linear_model.coef_
):
    print(
        feature,
        "->",
        round(coefficient, 4)
    )

print()
print("Intercept:", round(linear_model.intercept_, 4))
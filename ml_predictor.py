# ============================================================================
# Filename: ml_predictor.py
# Description: Scikit-Learn Expenditure Forecasting & Z-Score Anomaly Detection
# ============================================================================

import pandas as pd
import numpy as np
from sklearn.linear_model import LinearRegression


def detect_expense_anomaly(past_amounts, new_amount, z_threshold=2.0):
    """
    Evaluates whether a new expense is a statistical outlier using Z-Score.
    Requires at least 5 historical expenses in the same category.
    """
    if len(past_amounts) < 5:
        return False

    arr = np.array(past_amounts, dtype=float)
    mean = np.mean(arr)
    std = np.std(arr)

    if std == 0:
        return False

    z_score = (float(new_amount) - mean) / std
    return bool(z_score > z_threshold)


def predict_next_month_expense(transactions):
    """
    Accepts a list of dicts [{'trans_date': 'YYYY-MM-DD', 'amount': float}, ...]
    for Expense records and forecasts next month's total spending.
    Uses a dual-regime strategy:
      - Cold-start (< 3 months): Moving Average fallback
      - Mature (>= 3 months): Scikit-Learn Linear Regression
    """
    if not transactions:
        return {
            "status": "insufficient_data",
            "predicted_amount": 0.0,
            "months_analyzed": 0,
            "history_labels": [],
            "history_values": []
        }

    df = pd.DataFrame(transactions)
    df['trans_date'] = pd.to_datetime(df['trans_date'])
    df['amount'] = df['amount'].astype(float)
    df['month_str'] = df['trans_date'].dt.strftime('%Y-%m')

    # Aggregate total spending per calendar month
    monthly = df.groupby('month_str')['amount'].sum().reset_index().sort_values('month_str')
    n_months = len(monthly)

    history_labels = monthly['month_str'].tolist()
    history_values = [round(val, 2) for val in monthly['amount'].tolist()]

    if n_months < 3:
        # Cold-start fallback: Simple Moving Average
        avg_spend = round(float(monthly['amount'].mean()), 2)
        return {
            "status": "moving_average",
            "predicted_amount": avg_spend,
            "months_analyzed": n_months,
            "history_labels": history_labels,
            "history_values": history_values
        }

    # Supervised Linear Regression for >= 3 months of history
    X = np.arange(n_months).reshape(-1, 1)
    y = monthly['amount'].values

    model = LinearRegression()
    model.fit(X, y)

    next_index = np.array([[n_months]])
    raw_prediction = float(model.predict(next_index)[0])
    predicted_amount = round(max(0.0, raw_prediction), 2)

    return {
        "status": "ml_regression",
        "predicted_amount": predicted_amount,
        "months_analyzed": n_months,
        "history_labels": history_labels,
        "history_values": history_values
    }
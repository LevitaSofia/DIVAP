import pandas as pd
import numpy as np


def rsi(closes: pd.Series, period: int = 14) -> pd.Series:
    delta    = closes.diff()
    gain     = delta.clip(lower=0)
    loss     = -delta.clip(upper=0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    rs = avg_gain / avg_loss
    return 100 - 100 / (1 + rs)


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(window=period).mean()


def find_pivot_lows(df: pd.DataFrame, rsi_vals: pd.Series, left: int, right: int) -> dict:
    """
    Retorna {confirm_idx: {price, rsi, high, low}} onde confirm_idx = pivot_idx + right.
    Equivalente ao ta.pivotlow do Pine Script: o valor só fica disponível 'right' barras depois.
    """
    pivots: dict = {}
    n = len(df)
    for i in range(left, n - right):
        window = df["low"].iloc[i - left : i + right + 1]
        if df["low"].iloc[i] <= window.min():
            confirm = i + right
            if confirm not in pivots or df["low"].iloc[i] < pivots[confirm]["price"]:
                pivots[confirm] = {
                    "price": float(df["low"].iloc[i]),
                    "rsi":   float(rsi_vals.iloc[i]) if not np.isnan(rsi_vals.iloc[i]) else 0.0,
                    "high":  float(df["high"].iloc[i]),
                    "low":   float(df["low"].iloc[i]),
                }
    return pivots


def find_pivot_highs(df: pd.DataFrame, rsi_vals: pd.Series, left: int, right: int) -> dict:
    """
    Retorna {confirm_idx: {price, rsi, high, low}} onde confirm_idx = pivot_idx + right.
    """
    pivots: dict = {}
    n = len(df)
    for i in range(left, n - right):
        window = df["high"].iloc[i - left : i + right + 1]
        if df["high"].iloc[i] >= window.max():
            confirm = i + right
            if confirm not in pivots or df["high"].iloc[i] > pivots[confirm]["price"]:
                pivots[confirm] = {
                    "price": float(df["high"].iloc[i]),
                    "rsi":   float(rsi_vals.iloc[i]) if not np.isnan(rsi_vals.iloc[i]) else 0.0,
                    "high":  float(df["high"].iloc[i]),
                    "low":   float(df["low"].iloc[i]),
                }
    return pivots

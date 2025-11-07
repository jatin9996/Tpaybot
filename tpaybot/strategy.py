"""Technical indicator calculation and signal generation."""

from __future__ import annotations

import numpy as np
import pandas as pd
from ta.momentum import RSIIndicator
from ta.trend import EMAIndicator

from .config import StrategyConfig


def prepare_dataframe(raw: pd.DataFrame) -> pd.DataFrame:
    """Ensure the OHLCV dataframe has the expected structure and index."""

    df = raw.copy()
    if "datetime" not in df.columns:
        df["datetime"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df.set_index("datetime", inplace=True)
    return df


def generate_signals(df: pd.DataFrame, strategy: StrategyConfig) -> pd.DataFrame:
    """Return dataframe enriched with EMA/RSI indicators and last-bar signal."""

    closes = df["close"].astype(float)

    ema_short = EMAIndicator(closes, window=strategy.ma_short).ema_indicator()
    ema_long = EMAIndicator(closes, window=strategy.ma_long).ema_indicator()
    rsi = RSIIndicator(closes, window=strategy.rsi_period).rsi()

    enriched = df.copy()
    enriched["ema_short"] = ema_short
    enriched["ema_long"] = ema_long
    enriched["rsi"] = rsi

    signal = np.zeros(len(enriched), dtype=int)
    if len(enriched) >= 2:
        prev = enriched.iloc[-2]
        last = enriched.iloc[-1]

        if (
            prev["ema_short"] <= prev["ema_long"]
            and last["ema_short"] > last["ema_long"]
            and last["rsi"] <= strategy.rsi_buy_threshold
        ):
            signal[-1] = 1
        elif (
            prev["ema_short"] >= prev["ema_long"]
            and last["ema_short"] < last["ema_long"]
            and last["rsi"] >= strategy.rsi_sell_threshold
        ):
            signal[-1] = -1

    enriched["signal"] = signal
    return enriched


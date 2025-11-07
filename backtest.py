"""Backtesting utility for the TPay EMA/RSI strategy."""

from __future__ import annotations

import argparse
import logging
from dataclasses import replace
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from tpaybot.config import BotConfig, RiskConfig, StrategyConfig, load_configuration
from tpaybot.exchange import initialize_exchange
from tpaybot.strategy import generate_signals, prepare_dataframe


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run EMA/RSI strategy backtest")
    parser.add_argument("--symbol", help="Override trading pair symbol")
    parser.add_argument("--timeframe", help="Override timeframe for OHLCV fetch")
    parser.add_argument("--limit", type=int, default=500, help="Number of candles to evaluate")
    parser.add_argument("--fee", type=float, default=0.001, help="Trading fee per trade (fraction)")
    parser.add_argument("--cash", type=float, default=1000.0, help="Initial quote balance for backtest")
    parser.add_argument("--csv", type=Path, help="Optional CSV file with OHLCV data (timestamp,open,high,low,close,volume)")
    parser.add_argument("--output", type=Path, help="Optional path to write enriched OHLCV with indicators")
    return parser.parse_args()


def load_ohlcv(cfg: BotConfig, limit: int, csv_path: Optional[Path]) -> pd.DataFrame:
    if csv_path:
        logging.info("Loading candles from %s", csv_path)
        df = pd.read_csv(csv_path)
        return prepare_dataframe(df)

    exchange = initialize_exchange(cfg)
    logging.info(
        "Fetching %d candles for %s %s", limit, cfg.exchange_id, cfg.symbol
    )
    candles = exchange.fetch_ohlcv(cfg.symbol, timeframe=cfg.timeframe, limit=limit)
    df = pd.DataFrame(candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
    return prepare_dataframe(df)


def run_backtest(
    data: pd.DataFrame,
    strategy: StrategyConfig,
    risk: RiskConfig,
    initial_cash: float,
    fee_rate: float,
) -> dict:
    enriched = generate_signals(data, strategy)

    base_balance = 0.0
    quote_balance = float(initial_cash)
    equity_curve = []
    trades = []
    last_entry_price: Optional[float] = None

    for ts, row in enriched.iterrows():
        price = float(row["close"])
        signal = int(row["signal"])

        # stop-loss / take-profit logic for backtest mirrors runtime behaviour
        if base_balance > 0 and last_entry_price is not None:
            if risk.stop_loss_pct > 0:
                stop_price = last_entry_price * (1 - risk.stop_loss_pct / 100)
                if price <= stop_price:
                    quote_balance += base_balance * price * (1 - fee_rate)
                    trades.append((ts, "stop_loss", base_balance, price))
                    base_balance = 0.0
                    last_entry_price = None
                    equity_curve.append((ts, quote_balance))
                    continue
            if risk.take_profit_pct > 0:
                tp_price = last_entry_price * (1 + risk.take_profit_pct / 100)
                if price >= tp_price:
                    quote_balance += base_balance * price * (1 - fee_rate)
                    trades.append((ts, "take_profit", base_balance, price))
                    base_balance = 0.0
                    last_entry_price = None
                    equity_curve.append((ts, quote_balance))
                    continue

        if signal == 1 and quote_balance >= risk.min_quote_balance:
            order_size = min(risk.trade_amount_quote, quote_balance)
            if order_size >= risk.min_quote_balance:
                base_purchased = (order_size / price) * (1 - fee_rate)
                base_balance += base_purchased
                quote_balance -= order_size
                trades.append((ts, "buy", base_purchased, price))
                last_entry_price = price

        elif signal == -1 and base_balance > 0:
            amount_base = min(base_balance, risk.trade_amount_quote / price)
            if amount_base > 0:
                quote_balance += amount_base * price * (1 - fee_rate)
                base_balance -= amount_base
                trades.append((ts, "sell", amount_base, price))
                if base_balance <= 0:
                    base_balance = 0.0
                    last_entry_price = None

        equity = quote_balance + base_balance * price
        equity_curve.append((ts, equity))

    equity_series = pd.Series({ts: value for ts, value in equity_curve})
    peak = equity_series.cummax()
    drawdown = (equity_series - peak) / peak

    return {
        "trades": trades,
        "equity_curve": equity_series,
        "final_equity": equity_series.iloc[-1],
        "total_return_pct": (equity_series.iloc[-1] / initial_cash - 1) * 100,
        "max_drawdown_pct": drawdown.min() * 100,
        "trade_count": len(trades),
    }


def main() -> None:
    args = parse_args()
    configure_logging()

    bot_cfg, strat_cfg, risk_cfg = load_configuration()

    if args.symbol:
        bot_cfg = replace(bot_cfg, symbol=args.symbol.upper())
    if args.timeframe:
        bot_cfg = replace(bot_cfg, timeframe=args.timeframe)

    data = load_ohlcv(bot_cfg, args.limit, args.csv)

    result = run_backtest(data, strat_cfg, risk_cfg, args.cash, args.fee)

    logging.info("Backtest complete on %d trades", result["trade_count"])
    logging.info("Final equity: %.2f (%.2f%%)", result["final_equity"], result["total_return_pct"])
    logging.info("Max drawdown: %.2f%%", result["max_drawdown_pct"])

    if args.output:
        enriched = generate_signals(data, strat_cfg)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        enriched.to_csv(args.output)
        logging.info("Enriched candles written to %s", args.output)

    if result["trade_count"] > 0:
        summary = pd.DataFrame(result["trades"], columns=["timestamp", "type", "amount", "price"])
        print(summary.tail())


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


if __name__ == "__main__":
    main()


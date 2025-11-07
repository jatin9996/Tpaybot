"""Trading bot core loop implementation."""

from __future__ import annotations

import csv
import logging
from datetime import datetime, timedelta
from pathlib import Path
from time import sleep
from typing import Dict, Optional, Tuple
from urllib import request
from urllib.error import URLError

import ccxt  # type: ignore
import pandas as pd

from .config import BotConfig, RiskConfig, StrategyConfig
from .strategy import generate_signals, prepare_dataframe


class TradingBot:
    """Simple EMA crossover with RSI confirmation trading bot."""

    def __init__(
        self,
        exchange: ccxt.Exchange,
        bot_cfg: BotConfig,
        strat_cfg: StrategyConfig,
        risk_cfg: RiskConfig,
    ) -> None:
        self.exchange = exchange
        self.bot_cfg = bot_cfg
        self.strat_cfg = strat_cfg
        self.risk_cfg = risk_cfg

        self._market_cache: Optional[Dict[str, object]] = None
        self._last_trade_time: datetime = datetime.utcnow() - timedelta(days=1)
        self._last_entry_price: Optional[float] = None
        self._trade_log_path: Optional[Path] = self._initialise_trade_log(risk_cfg.trade_log_path)

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------

    def run_once(self) -> None:
        candles = self._fetch_candles()
        enriched = generate_signals(candles, self.strat_cfg)
        last_row = enriched.iloc[-1]

        price = float(last_row["close"])
        signal = int(last_row["signal"])

        logging.info(
            "price=%.8f ema_short=%.8f ema_long=%.8f rsi=%.2f signal=%d",
            price,
            float(last_row["ema_short"]),
            float(last_row["ema_long"]),
            float(last_row["rsi"]),
            signal,
        )

        base_balance, quote_balance = self._get_balances()
        logging.info("Balances base=%.8f quote=%.2f", base_balance, quote_balance)

        if self._check_risk_exits(price, base_balance):
            return

        if signal == 0 or not self._ready_for_trade():
            return

        self._execute_signal(signal, price, base_balance, quote_balance)

    def run_forever(self) -> None:
        logging.info(
            "Starting trading bot (dry_run=%s) on %s %s",
            self.bot_cfg.dry_run,
            self.bot_cfg.exchange_id,
            self.bot_cfg.symbol,
        )
        while True:
            try:
                self.run_once()
            except (ccxt.NetworkError, ccxt.RequestTimeout) as exc:
                logging.warning("Temporary network error: %s", exc, exc_info=True)
            except Exception as exc:  # pylint: disable=broad-except
                logging.exception("Unhandled error in run loop: %s", exc)

            sleep(self.bot_cfg.sleep_seconds)

    # ------------------------------------------------------------------
    # market data
    # ------------------------------------------------------------------

    def _market(self) -> Dict[str, object]:
        if self._market_cache is None:
            self._market_cache = self.exchange.market(self.bot_cfg.symbol)
        return self._market_cache

    def _fetch_candles(self) -> pd.DataFrame:
        candles = self.exchange.fetch_ohlcv(
            self.bot_cfg.symbol,
            timeframe=self.bot_cfg.timeframe,
            limit=self.bot_cfg.max_candles,
        )
        df = pd.DataFrame(candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df = prepare_dataframe(df)

        if df.shape[0] < self.strat_cfg.ma_long + 2:
            raise RuntimeError("Insufficient candles to compute indicators.")

        return df

    # ------------------------------------------------------------------
    # balances
    # ------------------------------------------------------------------

    def _get_balances(self) -> Tuple[float, float]:
        balance = self.exchange.fetch_balance()
        market = self._market()

        base = market["base"]
        quote = market["quote"]

        return self._extract_balance(balance, base), self._extract_balance(balance, quote)

    @staticmethod
    def _extract_balance(balance: Dict[str, object], currency: str) -> float:
        if "total" in balance and currency in balance["total"]:
            return float(balance["total"][currency] or 0.0)
        if currency in balance and isinstance(balance[currency], dict):
            return float(balance[currency].get("total", 0.0) or 0.0)
        return 0.0

    # ------------------------------------------------------------------
    # trading logic
    # ------------------------------------------------------------------

    def _ready_for_trade(self) -> bool:
        target_time = self._last_trade_time + timedelta(minutes=self.risk_cfg.cooldown_minutes)
        if datetime.utcnow() < target_time:
            logging.info("Cooldown active until %s", target_time.isoformat())
            return False
        return True

    def _check_risk_exits(self, price: float, base_balance: float) -> bool:
        if base_balance <= 0:
            return False
        if self._last_entry_price is None:
            return False

        stop_loss_triggered = False
        take_profit_triggered = False

        if self.risk_cfg.stop_loss_pct > 0:
            stop_price = self._last_entry_price * (1 - self.risk_cfg.stop_loss_pct / 100)
            if price <= stop_price:
                stop_loss_triggered = True

        if self.risk_cfg.take_profit_pct > 0:
            target_price = self._last_entry_price * (1 + self.risk_cfg.take_profit_pct / 100)
            if price >= target_price:
                take_profit_triggered = True

        if not (stop_loss_triggered or take_profit_triggered):
            return False

        reason = "stop_loss" if stop_loss_triggered else "take_profit"
        logging.info("%s triggered at price %.8f", reason.upper(), price)
        self._submit_order("sell", amount_base=base_balance, reason=reason)
        self._last_trade_time = datetime.utcnow()
        self._last_entry_price = None
        return True

    def _execute_signal(self, signal: int, price: float, base_balance: float, quote_balance: float) -> None:
        if signal == 1:
            amount_quote = min(self.risk_cfg.trade_amount_quote, quote_balance)
            if amount_quote < self.risk_cfg.min_quote_balance:
                logging.info(
                    "Skipping buy: quote balance %.2f is below minimum required %.2f",
                    quote_balance,
                    self.risk_cfg.min_quote_balance,
                )
                return
            logging.info("Submitting BUY for %s (quote %.2f)", self.bot_cfg.symbol, amount_quote)
            self._submit_order("buy", amount_quote=amount_quote, reason="signal")
            self._last_trade_time = datetime.utcnow()
            self._last_entry_price = price

        elif signal == -1:
            if base_balance <= 0:
                logging.info("No base balance to sell.")
                return
            amount_base = min(base_balance, self.risk_cfg.trade_amount_quote / price)
            notional_value = amount_base * price
            if notional_value < 1.0:
                logging.info("Sell amount too small (notional %.2f).", notional_value)
                return
            logging.info("Submitting SELL for %s (base %.8f)", self.bot_cfg.symbol, amount_base)
            self._submit_order("sell", amount_base=amount_base, reason="signal")
            self._last_trade_time = datetime.utcnow()
            self._last_entry_price = None

    # ------------------------------------------------------------------
    # order submission / post-processing
    # ------------------------------------------------------------------

    def _submit_order(
        self,
        side: str,
        *,
        amount_base: Optional[float] = None,
        amount_quote: Optional[float] = None,
        reason: str,
    ) -> None:
        order = self.place_market_order(side, amount_base=amount_base, amount_quote=amount_quote)
        self._record_trade(order, reason)
        self._send_alert(order, reason)

    def place_market_order(
        self,
        side: str,
        *,
        amount_base: Optional[float] = None,
        amount_quote: Optional[float] = None,
    ) -> Dict[str, object]:
        symbol = self.bot_cfg.symbol

        if self.bot_cfg.dry_run:
            simulated = {
                "id": f"dryrun-{datetime.utcnow().isoformat()}",
                "timestamp": datetime.utcnow().isoformat(),
                "status": "closed",
                "side": side,
                "symbol": symbol,
                "amount_base": amount_base,
                "amount_quote": amount_quote,
            }
            logging.info("[DRY_RUN] %s", simulated)
            return simulated

        try:
            if side == "buy":
                if amount_quote is not None:
                    params: Dict[str, object] = {"quoteOrderQty": amount_quote}
                    try:
                        return self.exchange.create_order(symbol, "market", side, None, None, params)
                    except (ccxt.InvalidOrder, ccxt.NotSupported):
                        ticker = self.exchange.fetch_ticker(symbol)
                        price = ticker.get("last") or ticker.get("close")
                        if not price:
                            raise RuntimeError("Unable to determine price for quoteOrderQty fallback.")
                        base_amount = amount_quote / float(price)
                        base_amount = self._amount_to_precision(base_amount)
                        return self.exchange.create_order(symbol, "market", side, base_amount)
                if amount_base is None:
                    raise ValueError("amount_base or amount_quote must be provided for buy orders.")
                tuned_amount = self._amount_to_precision(amount_base)
                return self.exchange.create_order(symbol, "market", side, tuned_amount)

            if amount_base is None:
                raise ValueError("amount_base is required for sell orders.")
            tuned_amount = self._amount_to_precision(amount_base)
            return self.exchange.create_order(symbol, "market", side, tuned_amount)

        except ccxt.InsufficientFunds as exc:
            logging.error("Order failed: insufficient funds: %s", exc)
            raise
        except ccxt.BaseError as exc:
            logging.error("Order failed: %s", exc)
            raise

    def _amount_to_precision(self, amount: float) -> float:
        if hasattr(self.exchange, "amount_to_precision"):
            return float(self.exchange.amount_to_precision(self.bot_cfg.symbol, amount))
        return float(amount)

    # ------------------------------------------------------------------
    # monitoring / observability
    # ------------------------------------------------------------------

    def _initialise_trade_log(self, trade_log_path: Optional[str]) -> Optional[Path]:
        if not trade_log_path:
            return None

        path = Path(trade_log_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            with path.open("w", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "timestamp",
                        "side",
                        "symbol",
                        "reason",
                        "amount_base",
                        "amount_quote",
                        "status",
                        "order_id",
                    ],
                )
                writer.writeheader()
        return path

    def _record_trade(self, order: Dict[str, object], reason: str) -> None:
        if not self._trade_log_path:
            return

        row = {
            "timestamp": order.get("timestamp", datetime.utcnow().isoformat()),
            "side": order.get("side"),
            "symbol": order.get("symbol"),
            "reason": reason,
            "amount_base": order.get("amount_base") or order.get("amount"),
            "amount_quote": order.get("amount_quote"),
            "status": order.get("status"),
            "order_id": order.get("id"),
        }

        with self._trade_log_path.open("a", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=row.keys())
            writer.writerow(row)

    def _send_alert(self, order: Dict[str, object], reason: str) -> None:
        if not self.bot_cfg.alert_webhook_url:
            return

        payload = (
            f"TPayBot {reason} order executed:\n"
            f"Symbol: {order.get('symbol')}\n"
            f"Side: {order.get('side')}\n"
            f"Status: {order.get('status')}\n"
            f"Order ID: {order.get('id')}"
        ).encode()

        req = request.Request(
            self.bot_cfg.alert_webhook_url,
            data=payload,
            method="POST",
            headers={"Content-Type": "text/plain"},
        )

        try:
            with request.urlopen(req, timeout=5):
                logging.debug("Alert webhook delivered")
        except URLError as exc:
            logging.warning("Failed to deliver alert webhook: %s", exc)


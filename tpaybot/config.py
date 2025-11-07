"""Configuration helpers for the TPay trading bot."""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from typing import Optional, Tuple

from dotenv import load_dotenv


@dataclass(slots=True)
class StrategyConfig:
    """Indicator and signal parameters."""

    ma_short: int = 12
    ma_long: int = 26
    rsi_period: int = 14
    rsi_buy_threshold: float = 40.0
    rsi_sell_threshold: float = 65.0


@dataclass(slots=True)
class RiskConfig:
    """Position sizing, risk controls, and monitoring settings."""

    trade_amount_quote: float = 50.0
    min_quote_balance: float = 10.0
    cooldown_minutes: int = 3
    stop_loss_pct: float = 0.0
    take_profit_pct: float = 0.0
    trade_log_path: Optional[str] = "logs/trades.csv"


@dataclass(slots=True)
class BotConfig:
    """Exchange connectivity and runtime configuration."""

    exchange_id: str = "binance"
    symbol: str = "BTC/USDT"
    timeframe: str = "5m"
    dry_run: bool = True
    sleep_seconds: int = 60
    max_candles: int = 200
    use_testnet: bool = False
    api_key: Optional[str] = None
    api_secret: Optional[str] = None
    api_password: Optional[str] = None
    alert_webhook_url: Optional[str] = None


def _env_float(key: str, default: float) -> float:
    value = os.getenv(key)
    return float(value) if value else default


def _env_int(key: str, default: int) -> int:
    value = os.getenv(key)
    return int(value) if value else default


def _env_bool(key: str, default: bool) -> bool:
    value = os.getenv(key)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_configuration() -> Tuple[BotConfig, StrategyConfig, RiskConfig]:
    """Load bot, strategy, and risk configuration from environment variables."""

    load_dotenv()

    bot_cfg = BotConfig(
        exchange_id=os.getenv("EXCHANGE", "binance").lower(),
        symbol=os.getenv("SYMBOL", "BTC/USDT").upper(),
        timeframe=os.getenv("TIMEFRAME", "5m"),
        dry_run=_env_bool("DRY_RUN", True),
        sleep_seconds=_env_int("SLEEP_SECONDS", 60),
        max_candles=_env_int("MAX_CANDLES", 200),
        use_testnet=_env_bool("USE_TESTNET", False),
        api_key=os.getenv("API_KEY"),
        api_secret=os.getenv("API_SECRET"),
        api_password=os.getenv("API_PASSWORD"),
        alert_webhook_url=os.getenv("ALERT_WEBHOOK_URL"),
    )

    strat_cfg = StrategyConfig(
        ma_short=_env_int("MA_SHORT", 12),
        ma_long=_env_int("MA_LONG", 26),
        rsi_period=_env_int("RSI_PERIOD", 14),
        rsi_buy_threshold=_env_float("RSI_BUY", 40.0),
        rsi_sell_threshold=_env_float("RSI_SELL", 65.0),
    )

    risk_cfg = RiskConfig(
        trade_amount_quote=_env_float("TRADE_AMOUNT_USD", 50.0),
        min_quote_balance=_env_float("MIN_USD_BALANCE", 10.0),
        cooldown_minutes=_env_int("COOLDOWN_MINUTES", 3),
        stop_loss_pct=_env_float("STOP_LOSS_PCT", 0.0),
        take_profit_pct=_env_float("TAKE_PROFIT_PCT", 0.0),
        trade_log_path=os.getenv("TRADE_LOG_PATH", "logs/trades.csv"),
    )

    if strat_cfg.ma_short >= strat_cfg.ma_long:
        raise ValueError("MA_SHORT must be strictly less than MA_LONG for crossover strategy.")

    return bot_cfg, strat_cfg, risk_cfg


def override_bot_config(bot: BotConfig, **updates) -> BotConfig:
    """Return a modified copy of a bot configuration with selected attributes updated."""

    return replace(bot, **updates)


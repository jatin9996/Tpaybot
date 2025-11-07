"""Exchange bootstrap helpers."""

from __future__ import annotations

import logging
from typing import Dict

import ccxt  # type: ignore

from .config import BotConfig


def initialize_exchange(config: BotConfig) -> ccxt.Exchange:
    """Instantiate and return a ccxt exchange client with sane defaults."""

    if not config.dry_run and (not config.api_key or not config.api_secret):
        raise ValueError("API_KEY and API_SECRET must be set when DRY_RUN is false.")

    exchange_class = getattr(ccxt, config.exchange_id)

    params: Dict[str, object] = {"enableRateLimit": True}
    if config.api_key:
        params["apiKey"] = config.api_key
    if config.api_secret:
        params["secret"] = config.api_secret
    if config.api_password:
        params["password"] = config.api_password

    exchange: ccxt.Exchange = exchange_class(params)

    if config.use_testnet:
        exchange.set_sandbox_mode(True)
        logging.info("Sandbox/testnet mode enabled for %s", config.exchange_id)

    return exchange


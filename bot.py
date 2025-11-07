"""Entry point for running the TPay trading bot."""

from __future__ import annotations

import logging
import os
import sys

from tpaybot.config import load_configuration
from tpaybot.exchange import initialize_exchange
from tpaybot.trader import TradingBot


def configure_logging() -> None:
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
        stream=sys.stdout,
    )


def main() -> None:
    configure_logging()
    bot_cfg, strat_cfg, risk_cfg = load_configuration()
    logging.info("Configuration loaded: %s", bot_cfg)
    logging.info("Strategy: %s", strat_cfg)
    logging.info("Risk: %s", risk_cfg)

    exchange = initialize_exchange(bot_cfg)
    bot = TradingBot(exchange, bot_cfg, strat_cfg, risk_cfg)
    bot.run_forever()


if __name__ == "__main__":
    main()


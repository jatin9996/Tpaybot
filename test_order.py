"""Utility script to exercise small testnet orders for exchange validation."""

from __future__ import annotations

import argparse
import logging
from dataclasses import replace

from tpaybot.config import load_configuration
from tpaybot.exchange import initialize_exchange
from tpaybot.trader import TradingBot


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Submit a single test order using ccxt")
    parser.add_argument("side", choices=["buy", "sell"], help="Order side")
    parser.add_argument(
        "--quote",
        type=float,
        help="Quote currency amount to spend (for buy). Uses quoteOrderQty where supported.",
    )
    parser.add_argument(
        "--base",
        type=float,
        help="Base currency amount to sell (for sell).",
    )
    parser.add_argument(
        "--use-testnet",
        action="store_true",
        help="Force sandbox/testnet mode where the exchange supports it.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not place a real order (overrides DRY_RUN=false in .env)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Logging level (DEBUG, INFO, ...)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(level=getattr(logging, args.log_level.upper(), logging.INFO))

    bot_cfg, strat_cfg, risk_cfg = load_configuration()

    if args.use_testnet:
        bot_cfg = replace(bot_cfg, use_testnet=True)
    if args.dry_run:
        bot_cfg = replace(bot_cfg, dry_run=True)
    else:
        bot_cfg = replace(bot_cfg, dry_run=False)

    exchange = initialize_exchange(bot_cfg)
    bot = TradingBot(exchange, bot_cfg, strat_cfg, risk_cfg)

    logging.info(
        "Submitting %s order on %s (dry_run=%s)",
        args.side,
        bot_cfg.symbol,
        bot_cfg.dry_run,
    )

    if args.side == "buy" and not args.quote and not args.base:
        raise SystemExit("Provide --quote for buy orders or --base for explicit base amount.")
    if args.side == "sell" and not args.base:
        raise SystemExit("Provide --base for sell orders.")

    order = bot.place_market_order(
        args.side,
        amount_quote=args.quote,
        amount_base=args.base,
    )

    logging.info("Order response: %s", order)


if __name__ == "__main__":
    main()


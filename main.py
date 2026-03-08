"""
TraBot — Halal momentum trading bot.

Full pipeline:
    Market Data → Scanner → Halal Filter → Feature Engine →
    Alpha Model → Risk Manager → Execution Engine → Broker
                                        ↕
                Trade Exit ← Position Manager ← Monitor

Conservative rules:
    • Trade only top 1 signal per cycle
    • Max 1 open position (v1)
    • No same-day re-entry
    • Cooldown after stop-loss exit
"""

from __future__ import annotations
import time
import sys

from config import settings
from market_data import AlpacaMarketData
from scanner import HalalScanner
from feature_engine import FeatureEngine
from alpha_model import AlphaModel
from risk_manager import RiskManager
from position_manager import PositionManager
from execution_engine import ExecutionEngine
from trade_exit import TradeExit
from trade_logger import TradeLogger
from monitor import Monitor


# ──────────────────────────────────────────────────────────────────────
# Initialise every subsystem
# ──────────────────────────────────────────────────────────────────────
def build_system() -> dict:
    """Create and wire all components."""
    logger = TradeLogger()
    logger.info("Initialising TraBot subsystems …")

    market = AlpacaMarketData()
    scanner = HalalScanner()
    features = FeatureEngine()
    alpha = AlphaModel(min_probability=settings.min_probability)

    risk = RiskManager(
        max_risk_per_trade_pct=settings.max_risk_per_trade_pct,
        max_open_positions=settings.max_open_positions,
        daily_loss_limit_pct=settings.daily_loss_limit_pct,
        max_position_pct=settings.max_position_pct,
        max_notional_per_trade=settings.max_notional_per_trade,
        stop_loss_cooldown_seconds=settings.stop_loss_cooldown_seconds,
    )

    positions = PositionManager()
    execution = ExecutionEngine()

    exits = TradeExit(
        take_profit_pct=settings.take_profit_pct,
        stop_loss_pct=settings.stop_loss_pct,
        max_holding_seconds=settings.max_holding_minutes * 60,
    )

    monitor = Monitor()

    logger.info("All subsystems ready.")
    logger.log_portfolio(positions.summary())

    return {
        "logger": logger,
        "market": market,
        "scanner": scanner,
        "features": features,
        "alpha": alpha,
        "risk": risk,
        "positions": positions,
        "execution": execution,
        "exits": exits,
        "monitor": monitor,
    }


# ──────────────────────────────────────────────────────────────────────
# One full trading cycle
# ──────────────────────────────────────────────────────────────────────
def run_cycle(ctx: dict) -> None:
    """Execute one scan → signal → trade → exit cycle."""
    logger: TradeLogger = ctx["logger"]
    market: AlpacaMarketData = ctx["market"]
    scanner: HalalScanner = ctx["scanner"]
    features: FeatureEngine = ctx["features"]
    alpha: AlphaModel = ctx["alpha"]
    risk: RiskManager = ctx["risk"]
    positions: PositionManager = ctx["positions"]
    execution: ExecutionEngine = ctx["execution"]
    exits: TradeExit = ctx["exits"]
    monitor: Monitor = ctx["monitor"]

    # 0. Health check ------------------------------------------------
    if not monitor.is_healthy(positions, logger):
        logger.error("Health check FAILED — skipping this cycle")
        return

    if not settings.dry_run and not monitor.is_market_open():
        logger.info("Market is closed — skipping cycle")
        return

    if settings.dry_run:
        logger.info("DRY RUN mode — market-open check bypassed")

    # 1. Check exits on existing positions ---------------------------
    closed = exits.check_exits(positions, execution, logger)
    if closed:
        logger.info(f"Closed {len(closed)} position(s) this cycle")
        for rec in closed:
            if "stop_loss" in rec.get("reason", ""):
                risk.record_stop_loss()

    # 2. Scan for new candidates -------------------------------------
    logger.info("Fetching active symbols …")
    symbols = market.get_active_symbols(limit=settings.symbol_universe_size)
    if not symbols:
        logger.warning("No active symbols returned — using fallback")
        symbols = ["AAPL", "MSFT", "NVDA", "AMD", "TSLA", "AMZN", "META", "GOOGL"]

    logger.info(f"Scanning {len(symbols)} symbols …")
    candidates = scanner.scan(symbols)
    logger.log_scan_results(candidates)

    if not candidates:
        logger.info("No halal candidates this cycle")
        return

    # 3. Feature engine (also applies hard safety gates) -------------
    candidates = features.enrich(candidates)
    if not candidates:
        logger.info("All candidates rejected by feature gates")
        return

    logger.info(f"{len(candidates)} candidate(s) passed feature gates")

    # 4. Alpha model ---------------------------------------------------
    signals = alpha.predict(candidates)
    logger.log_alpha_predictions(signals)

    if not signals:
        logger.info("No signals above probability threshold")
        return

    # 5. Trade only top 1 signal per cycle ----------------------------
    sig = signals[0]
    sym = sig["symbol"]
    price = sig["price"]
    stop = exits.compute_stop_loss(price)

    # Pass volatility from features into risk check
    vol_pct = sig.get("features", {}).get("volatility_pct", 0.0)

    check = risk.check_trade(
        sym, price, stop, positions, logger,
        volatility_pct=vol_pct,
    )

    if not check["allowed"]:
        logger.info(f"Risk blocked {sym}: {check['reason']}")
    else:
        qty = check["qty"]
        logger.info(
            f"Signal: BUY {qty} {sym} @ ~{price:.2f}  "
            f"prob={sig['probability_up']:.2f}  "
            f"SL={stop:.2f}  TP={exits.compute_take_profit(price):.2f}"
        )

        if settings.dry_run:
            logger.info(f"  [DRY RUN] Would buy {qty} {sym} — no order placed")
        elif not settings.trading_enabled:
            logger.info(f"  (TRADING_ENABLED=false, skipping order)")
        else:
            order = execution.buy(sym, qty, logger)
            if order:
                fill = execution.wait_for_fill(order["id"], timeout=15)
                if fill:
                    fill_price = float(fill.get("filled_avg_price", price))
                    positions.open_position(sym, qty, fill_price)
                    risk.record_trade(sym)
                    logger.log_trade_entry(sym, qty, fill_price)
                else:
                    logger.warning(f"Order for {sym} did not fill — cancelling")
                    execution.cancel_order(order["id"])

    # 6. Portfolio snapshot --------------------------------------------
    positions.refresh()
    logger.log_portfolio(positions.summary())


# ──────────────────────────────────────────────────────────────────────
# Main loop
# ──────────────────────────────────────────────────────────────────────
def main() -> None:
    print("=" * 60)
    print("  TraBot — Halal Momentum Trading System")
    print("  Long only | No margin | No shorts | No options")
    print("=" * 60)

    ctx = build_system()
    logger: TradeLogger = ctx["logger"]
    monitor: Monitor = ctx["monitor"]

    # Show market status
    clock = monitor.get_clock()
    is_open = clock.get("is_open", False)
    logger.info(f"Market open: {is_open}")
    if not is_open:
        logger.info(f"Next open: {clock.get('next_open', '?')}")
        logger.info(f"Next close: {clock.get('next_close', '?')}")

    interval = settings.scan_interval_seconds
    mode = "DRY RUN" if settings.dry_run else ("LIVE" if settings.trading_enabled else "SIGNALS ONLY")
    logger.info(f"Mode: {mode} | Scan interval: {interval}s")

    try:
        if settings.dry_run:
            logger.info("─" * 50)
            run_cycle(ctx)
            logger.info("Dry run complete.")
        else:
            while True:
                logger.info("─" * 50)
                run_cycle(ctx)
                logger.info(f"Sleeping {interval}s …")
                time.sleep(interval)
    except KeyboardInterrupt:
        logger.info("Bot stopped by user (Ctrl+C)")
    except Exception as exc:
        logger.error(f"Fatal error: {exc}")
        raise
    finally:
        logger.info("Shutting down TraBot.")


if __name__ == "__main__":
    main()
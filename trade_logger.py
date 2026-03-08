"""
Trade Logger — records every event the system produces.

Writes to:
    • Console (always)
    • ``logs/trabot.log``  (rolling daily file)
    • ``logs/trades.csv``  (append-only trade journal)
"""

from __future__ import annotations
import csv
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any


_LOG_DIR = Path("logs")
_LOG_DIR.mkdir(exist_ok=True)

# ------------------------------------------------------------------ #
# Python logger (file + console)
# ------------------------------------------------------------------ #
_logger = logging.getLogger("trabot")
_logger.setLevel(logging.DEBUG)

_fmt = logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s", datefmt="%H:%M:%S")

_fh = logging.FileHandler(_LOG_DIR / "trabot.log", encoding="utf-8")
_fh.setLevel(logging.DEBUG)
_fh.setFormatter(_fmt)

_ch = logging.StreamHandler()
_ch.setLevel(logging.INFO)
_ch.setFormatter(_fmt)

_logger.addHandler(_fh)
_logger.addHandler(_ch)

# ------------------------------------------------------------------ #
# CSV trade journal header
# ------------------------------------------------------------------ #
_TRADE_CSV = _LOG_DIR / "trades.csv"
_CSV_FIELDS = [
    "timestamp", "symbol", "side", "qty",
    "entry_price", "exit_price", "pnl", "reason", "holding_seconds",
]

if not _TRADE_CSV.exists():
    with open(_TRADE_CSV, "w", newline="") as f:
        csv.DictWriter(f, fieldnames=_CSV_FIELDS).writeheader()


# ------------------------------------------------------------------ #
# TradeLogger class
# ------------------------------------------------------------------ #
class TradeLogger:
    """Structured logging for every subsystem."""

    def __init__(self) -> None:
        self.log = _logger

    # ---- general info / debug ------------------------------------
    def info(self, msg: str) -> None:
        self.log.info(msg)

    def debug(self, msg: str) -> None:
        self.log.debug(msg)

    def warning(self, msg: str) -> None:
        self.log.warning(msg)

    def error(self, msg: str) -> None:
        self.log.error(msg)

    # ---- scanner / model -----------------------------------------
    def log_scan_results(self, candidates: list[dict[str, Any]]) -> None:
        self.log.info(f"Scanner found {len(candidates)} halal candidates")
        for c in candidates[:5]:
            self.log.debug(
                f"  {c['symbol']:5} price={c.get('price', 0):.2f} "
                f"chg={c.get('pct_change', 0):.2f}%  vol={c.get('volume', 0)}"
            )

    def log_alpha_predictions(self, predictions: list[dict[str, Any]]) -> None:
        self.log.info(f"Alpha model returned {len(predictions)} signals")
        for p in predictions[:5]:
            self.log.debug(
                f"  {p['symbol']:5} prob_up={p.get('probability_up', 0):.2f}"
            )

    # ---- risk events ---------------------------------------------
    def log_risk_event(self, symbol: str, reason: str) -> None:
        self.log.warning(f"RISK BLOCKED  {symbol}: {reason}")

    # ---- orders --------------------------------------------------
    def log_order(
        self, symbol: str, side: str, qty: int, order_id: str, status: str
    ) -> None:
        self.log.info(f"ORDER  {side} {qty} {symbol}  id={order_id}  status={status}")

    # ---- trade exits (written to CSV as well) --------------------
    def log_trade_exit(self, record: dict[str, Any]) -> None:
        sym = record["symbol"]
        pnl = record.get("pnl", 0)
        reason = record.get("reason", "")
        self.log.info(f"EXIT   {sym}  P&L=${pnl:,.2f}  reason={reason}")

        row = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "symbol": sym,
            "side": "SELL",
            "qty": record.get("qty", 0),
            "entry_price": record.get("entry_price", 0),
            "exit_price": record.get("exit_price", 0),
            "pnl": pnl,
            "reason": reason,
            "holding_seconds": record.get("holding_seconds", 0),
        }
        try:
            with open(_TRADE_CSV, "a", newline="") as f:
                csv.DictWriter(f, fieldnames=_CSV_FIELDS).writerow(row)
        except Exception as exc:
            self.log.error(f"Failed to write trade CSV: {exc}")

    def log_trade_entry(self, symbol: str, qty: int, price: float) -> None:
        self.log.info(f"ENTRY  BUY {qty} {symbol} @ {price:.2f}")

    # ---- portfolio snapshot --------------------------------------
    def log_portfolio(self, summary: str) -> None:
        for line in summary.splitlines():
            self.log.info(f"PORTFOLIO  {line}")

    # ---- monitoring / health -------------------------------------
    def log_health(self, checks: dict[str, bool]) -> None:
        for name, ok in checks.items():
            status = "OK" if ok else "FAIL"
            level = logging.INFO if ok else logging.ERROR
            self.log.log(level, f"HEALTH  {name}: {status}")

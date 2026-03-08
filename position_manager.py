"""
Position Manager — tracks open positions and portfolio state.

Responsibilities:
    • Store open positions (symbol, qty, entry price, entry time)
    • Calculate unrealised P&L per position and total
    • Track daily P&L (realised + unrealised)
    • Expose equity, cash, buying power
"""

from __future__ import annotations
import time
from dataclasses import dataclass, field
from typing import Any

import requests
from config import settings


@dataclass
class Position:
    """One open position."""
    symbol: str
    qty: int
    entry_price: float
    entry_time: float = field(default_factory=time.time)
    current_price: float = 0.0

    @property
    def market_value(self) -> float:
        return self.qty * self.current_price

    @property
    def cost_basis(self) -> float:
        return self.qty * self.entry_price

    @property
    def unrealised_pnl(self) -> float:
        return self.market_value - self.cost_basis

    @property
    def unrealised_pnl_pct(self) -> float:
        if self.cost_basis == 0:
            return 0.0
        return (self.unrealised_pnl / self.cost_basis) * 100.0

    @property
    def holding_seconds(self) -> float:
        return time.time() - self.entry_time


class PositionManager:
    """Track positions and portfolio value using the Alpaca account."""

    def __init__(self) -> None:
        self.headers = {
            "APCA-API-KEY-ID": settings.alpaca_api_key,
            "APCA-API-SECRET-KEY": settings.alpaca_api_secret,
        }
        self.positions: dict[str, Position] = {}
        self.realised_pnl_today: float = 0.0
        self._start_equity: float | None = None

        # Bootstrap from broker
        self._sync_account()
        self._sync_positions()

    # ------------------------------------------------------------------
    # Account / position sync
    # ------------------------------------------------------------------
    def _sync_account(self) -> None:
        """Pull account info from Alpaca."""
        url = f"{settings.alpaca_base_url}/v2/account"
        try:
            r = requests.get(url, headers=self.headers, timeout=15)
            r.raise_for_status()
            acct = r.json()
            self.equity = float(acct.get("equity", 0))
            self.cash = float(acct.get("cash", 0))
            self.buying_power = float(acct.get("buying_power", 0))
            if self._start_equity is None:
                self._start_equity = self.equity
        except Exception as exc:
            print(f"Error syncing account: {exc}")
            self.equity = 0.0
            self.cash = 0.0
            self.buying_power = 0.0

    def _sync_positions(self) -> None:
        """Pull open positions from Alpaca and reconcile local state."""
        url = f"{settings.alpaca_base_url}/v2/positions"
        try:
            r = requests.get(url, headers=self.headers, timeout=15)
            r.raise_for_status()
            broker_positions = r.json()
        except Exception as exc:
            print(f"Error syncing positions: {exc}")
            return

        synced: dict[str, Position] = {}
        for bp in broker_positions:
            sym = bp["symbol"]
            qty = int(float(bp.get("qty", 0)))
            entry = float(bp.get("avg_entry_price", 0))
            current = float(bp.get("current_price", entry))

            if sym in self.positions:
                pos = self.positions[sym]
                pos.qty = qty
                pos.entry_price = entry
                pos.current_price = current
            else:
                pos = Position(
                    symbol=sym,
                    qty=qty,
                    entry_price=entry,
                    current_price=current,
                )
            synced[sym] = pos

        self.positions = synced

    def refresh(self) -> None:
        """Full refresh from broker."""
        self._sync_account()
        self._sync_positions()

    # ------------------------------------------------------------------
    # Position tracking helpers
    # ------------------------------------------------------------------
    def open_position(self, symbol: str, qty: int, entry_price: float) -> None:
        """Record a new local position (called after fill)."""
        self.positions[symbol] = Position(
            symbol=symbol, qty=qty, entry_price=entry_price, current_price=entry_price
        )
        self.cash -= qty * entry_price

    def close_position(self, symbol: str, exit_price: float) -> float:
        """Remove local position and return realised P&L."""
        pos = self.positions.pop(symbol, None)
        if pos is None:
            return 0.0
        pnl = (exit_price - pos.entry_price) * pos.qty
        self.realised_pnl_today += pnl
        self.cash += pos.qty * exit_price
        return pnl

    # ------------------------------------------------------------------
    # P&L helpers
    # ------------------------------------------------------------------
    def total_unrealised_pnl(self) -> float:
        return sum(p.unrealised_pnl for p in self.positions.values())

    def total_pnl_today(self) -> float:
        return self.realised_pnl_today + self.total_unrealised_pnl()

    def daily_pnl_pct(self) -> float:
        if not self._start_equity or self._start_equity == 0:
            return 0.0
        return (self.total_pnl_today() / self._start_equity) * 100.0

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------
    def summary(self) -> str:
        lines = [
            f"Equity: ${self.equity:,.2f}  Cash: ${self.cash:,.2f}",
            f"Open positions: {len(self.positions)}",
            f"Daily P&L: ${self.total_pnl_today():,.2f} ({self.daily_pnl_pct():.2f}%)",
        ]
        for pos in self.positions.values():
            lines.append(
                f"  {pos.symbol:5} {pos.qty} shares @ {pos.entry_price:.2f} "
                f"now {pos.current_price:.2f} "
                f"P&L ${pos.unrealised_pnl:,.2f} ({pos.unrealised_pnl_pct:.2f}%)"
            )
        return "\n".join(lines)

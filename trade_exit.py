"""
Trade Exit System — decides when to close open positions.

Exit rules:
    • Take profit  (default +0.8 %)
    • Stop loss    (default -0.4 %)
    • Max holding time (default 10 minutes)
    • Trailing stop (optional)
"""

from __future__ import annotations
import time
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from position_manager import PositionManager, Position
    from execution_engine import ExecutionEngine
    from trade_logger import TradeLogger


class TradeExit:
    """Evaluate open positions and close those that hit an exit rule."""

    def __init__(
        self,
        take_profit_pct: float = 0.8,
        stop_loss_pct: float = 0.4,
        max_holding_seconds: float = 10 * 60,  # 10 minutes
        trailing_stop_pct: float | None = None,
    ) -> None:
        self.take_profit_pct = take_profit_pct
        self.stop_loss_pct = stop_loss_pct
        self.max_holding_seconds = max_holding_seconds
        self.trailing_stop_pct = trailing_stop_pct

        # Track per-symbol high-water mark for trailing stop
        self._high_water: dict[str, float] = {}

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def check_exits(
        self,
        position_mgr: "PositionManager",
        execution: "ExecutionEngine",
        logger: "TradeLogger | None" = None,
    ) -> list[dict[str, Any]]:
        """
        Scan all open positions and close those that meet an exit rule.

        Returns a list of dicts describing each closed trade.
        """
        closed: list[dict[str, Any]] = []

        # Refresh prices from broker
        position_mgr.refresh()

        for sym in list(position_mgr.positions.keys()):
            pos = position_mgr.positions[sym]
            reason = self._should_exit(pos)

            if reason is None:
                # Update trailing-stop high-water mark
                hw = self._high_water.get(sym, pos.entry_price)
                if pos.current_price > hw:
                    self._high_water[sym] = pos.current_price
                continue

            # Execute the exit
            print(f"  EXIT {sym}: {reason}")
            order = execution.sell(sym, pos.qty, logger=logger)

            if order:
                fill = execution.wait_for_fill(order["id"], timeout=15)
                fill_price = float(fill.get("filled_avg_price", pos.current_price)) if fill else pos.current_price
            else:
                fill_price = pos.current_price

            pnl = position_mgr.close_position(sym, fill_price)
            self._high_water.pop(sym, None)

            trade_record = {
                "symbol": sym,
                "side": "SELL",
                "qty": pos.qty,
                "entry_price": pos.entry_price,
                "exit_price": fill_price,
                "pnl": pnl,
                "reason": reason,
                "holding_seconds": pos.holding_seconds,
            }
            closed.append(trade_record)

            if logger:
                logger.log_trade_exit(trade_record)

        return closed

    def compute_stop_loss(self, entry_price: float) -> float:
        """Return the stop-loss price for a given entry."""
        return entry_price * (1 - self.stop_loss_pct / 100.0)

    def compute_take_profit(self, entry_price: float) -> float:
        """Return the take-profit price for a given entry."""
        return entry_price * (1 + self.take_profit_pct / 100.0)

    # ------------------------------------------------------------------
    # exit logic
    # ------------------------------------------------------------------
    def _should_exit(self, pos: "Position") -> str | None:
        """Return exit reason string, or ``None`` to keep holding."""
        pnl_pct = pos.unrealised_pnl_pct

        # Take profit
        if pnl_pct >= self.take_profit_pct:
            return f"take_profit ({pnl_pct:+.2f}%)"

        # Stop loss
        if pnl_pct <= -self.stop_loss_pct:
            return f"stop_loss ({pnl_pct:+.2f}%)"

        # Max holding time
        if pos.holding_seconds >= self.max_holding_seconds:
            mins = pos.holding_seconds / 60
            return f"max_hold_time ({mins:.1f} min)"

        # Trailing stop
        if self.trailing_stop_pct is not None:
            hw = self._high_water.get(pos.symbol, pos.entry_price)
            trail_price = hw * (1 - self.trailing_stop_pct / 100.0)
            if pos.current_price <= trail_price:
                return f"trailing_stop (high={hw:.2f}, trigger={trail_price:.2f})"

        return None

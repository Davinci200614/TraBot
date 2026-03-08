"""
Risk Manager — the safety system.

Conservative rules:
    • Long only, no margin, no shorts, no options
    • Max risk per trade 0.25 % of equity
    • Max position 5 % of equity
    • Max notional $5 000 per trade
    • Max 1 open position (v1)
    • Daily loss limit 1.5 %
    • If sizing produces 0 shares → do not trade (no forced min of 1)
    • Block trades whose stop distance is too tight relative to volatility
    • Cooldown after a stop-loss exit
    • No re-entry into the same symbol on the same day
"""

from __future__ import annotations
import time
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from position_manager import PositionManager
    from trade_logger import TradeLogger


class RiskManager:
    """Evaluate whether a proposed trade is safe to execute."""

    def __init__(
        self,
        max_risk_per_trade_pct: float = 0.25,
        max_open_positions: int = 1,
        daily_loss_limit_pct: float = 1.5,
        max_position_pct: float = 5.0,
        max_notional_per_trade: float = 5_000.0,
        stop_loss_cooldown_seconds: int = 300,
    ) -> None:
        self.max_risk_per_trade_pct = max_risk_per_trade_pct
        self.max_open_positions = max_open_positions
        self.daily_loss_limit_pct = daily_loss_limit_pct
        self.max_position_pct = max_position_pct
        self.max_notional_per_trade = max_notional_per_trade
        self.stop_loss_cooldown_seconds = stop_loss_cooldown_seconds

        # State: symbols traded today (no same-day re-entry)
        self._traded_today: set[str] = set()
        # State: last stop-loss exit timestamp
        self._last_stop_loss_time: float = 0.0

    # ------------------------------------------------------------------
    # cooldown / same-day helpers
    # ------------------------------------------------------------------
    def record_trade(self, symbol: str) -> None:
        """Call after a fill to prevent same-day re-entry."""
        self._traded_today.add(symbol)

    def record_stop_loss(self) -> None:
        """Call after a stop-loss exit to start a cooldown."""
        self._last_stop_loss_time = time.time()

    def reset_daily_state(self) -> None:
        """Call at start of each trading day."""
        self._traded_today.clear()
        self._last_stop_loss_time = 0.0

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def check_trade(
        self,
        symbol: str,
        price: float,
        stop_loss: float,
        position_mgr: "PositionManager",
        logger: "TradeLogger | None" = None,
        volatility_pct: float = 0.0,
    ) -> dict[str, Any]:
        """
        Return ``{"allowed": True/False, "reason": ..., "qty": int}``.
        """
        result: dict[str, Any] = {"allowed": True, "reason": "", "qty": 0}

        equity = position_mgr.equity
        cash = position_mgr.cash
        open_count = len(position_mgr.positions)

        def _block(reason: str) -> dict[str, Any]:
            result["allowed"] = False
            result["reason"] = reason
            if logger:
                logger.log_risk_event(symbol, reason)
            return result

        # ---- cooldown after stop-loss --------------------------------
        if self._last_stop_loss_time:
            elapsed = time.time() - self._last_stop_loss_time
            if elapsed < self.stop_loss_cooldown_seconds:
                remaining = int(self.stop_loss_cooldown_seconds - elapsed)
                return _block(f"Stop-loss cooldown ({remaining}s remaining)")

        # ---- same-day re-entry block ---------------------------------
        if symbol in self._traded_today:
            return _block(f"Already traded {symbol} today — no re-entry")

        # ---- daily loss limit ----------------------------------------
        daily_pnl_pct = position_mgr.daily_pnl_pct()
        if daily_pnl_pct <= -self.daily_loss_limit_pct:
            return _block(
                f"Daily loss limit reached ({daily_pnl_pct:.2f}% "
                f">= -{self.daily_loss_limit_pct}%)"
            )

        # ---- max open positions --------------------------------------
        if open_count >= self.max_open_positions:
            return _block(
                f"Max open positions reached ({open_count}/{self.max_open_positions})"
            )

        # ---- already holding this symbol? ----------------------------
        if symbol in position_mgr.positions:
            return _block(f"Already holding {symbol}")

        # ---- stop distance vs price ----------------------------------
        risk_per_share = abs(price - stop_loss) if stop_loss else 0.0
        if risk_per_share <= 0:
            return _block("Invalid stop-loss (risk per share ≤ 0)")

        # ---- stop distance too tight relative to volatility? ---------
        if volatility_pct > 0:
            stop_pct = (risk_per_share / price) * 100.0
            if stop_pct < volatility_pct * 0.25:
                return _block(
                    f"Stop distance ({stop_pct:.2f}%) too tight for "
                    f"volatility ({volatility_pct:.2f}%)"
                )

        # ---- position sizing -----------------------------------------
        # a) by risk budget
        max_dollar_risk = equity * (self.max_risk_per_trade_pct / 100.0)
        qty_by_risk = int(max_dollar_risk / risk_per_share)

        # b) by max exposure
        max_dollar_position = equity * (self.max_position_pct / 100.0)
        qty_by_exposure = int(max_dollar_position / price) if price else 0

        # c) by max notional
        qty_by_notional = int(self.max_notional_per_trade / price) if price else 0

        # d) by available cash (no margin)
        qty_by_cash = int(cash / price) if price else 0

        qty = min(qty_by_risk, qty_by_exposure, qty_by_notional, qty_by_cash)

        # If sizing produces 0 → do NOT trade (no forced min of 1)
        if qty <= 0:
            return _block(
                f"Position sizing returned 0 shares "
                f"(risk={qty_by_risk}, exp={qty_by_exposure}, "
                f"notional={qty_by_notional}, cash={qty_by_cash})"
            )

        # Sanity: notional must not exceed cash
        if price * qty > cash:
            return _block("Notional exceeds available cash")

        result["qty"] = qty
        return result

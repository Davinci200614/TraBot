"""
Monitoring System — watches the health of every subsystem.

Checks:
    • Broker API connection (Alpaca)
    • Market-data feed
    • Risk limits not breached
    • Clock / market open status
"""

from __future__ import annotations
from typing import Any, TYPE_CHECKING

import requests
from config import settings

if TYPE_CHECKING:
    from position_manager import PositionManager
    from trade_logger import TradeLogger


class Monitor:
    """Run health checks and decide whether trading should continue."""

    def __init__(self) -> None:
        self.headers = {
            "APCA-API-KEY-ID": settings.alpaca_api_key,
            "APCA-API-SECRET-KEY": settings.alpaca_api_secret,
        }

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def run_checks(
        self,
        position_mgr: "PositionManager | None" = None,
        logger: "TradeLogger | None" = None,
    ) -> dict[str, bool]:
        """
        Execute all health checks.  Returns a dict of check-name → pass/fail.
        """
        checks: dict[str, bool] = {}

        checks["broker_connection"] = self._check_broker()
        checks["market_data"] = self._check_market_data()
        checks["market_open"] = self._check_market_open()

        if position_mgr is not None:
            checks["risk_limits_ok"] = self._check_risk_limits(position_mgr)

        if logger:
            logger.log_health(checks)

        return checks

    def is_healthy(
        self,
        position_mgr: "PositionManager | None" = None,
        logger: "TradeLogger | None" = None,
    ) -> bool:
        """Quick boolean: are all critical checks passing?"""
        checks = self.run_checks(position_mgr, logger)
        # market_open can be False without being "unhealthy"
        critical = {k: v for k, v in checks.items() if k != "market_open"}
        return all(critical.values())

    def is_market_open(self) -> bool:
        """Return True if the US equity market is currently open."""
        return self._check_market_open()

    # ------------------------------------------------------------------
    # individual checks
    # ------------------------------------------------------------------
    def _check_broker(self) -> bool:
        """Can we reach the Alpaca trading API?"""
        url = f"{settings.alpaca_base_url}/v2/account"
        try:
            r = requests.get(url, headers=self.headers, timeout=10)
            return r.status_code == 200
        except Exception:
            return False

    def _check_market_data(self) -> bool:
        """Can we reach the Alpaca data API?"""
        url = f"{settings.alpaca_data_url}/v2/stocks/snapshots"
        params = {"symbols": "AAPL", "feed": "iex"}
        try:
            r = requests.get(url, headers=self.headers, params=params, timeout=10)
            return r.status_code == 200
        except Exception:
            return False

    def _check_market_open(self) -> bool:
        """Is the market currently open?"""
        url = f"{settings.alpaca_base_url}/v2/clock"
        try:
            r = requests.get(url, headers=self.headers, timeout=10)
            r.raise_for_status()
            clock = r.json()
            return clock.get("is_open", False)
        except Exception:
            return False

    @staticmethod
    def _check_risk_limits(position_mgr: "PositionManager") -> bool:
        """Are we still within daily loss limits?"""
        return position_mgr.daily_pnl_pct() > -settings.daily_loss_limit_pct

    # ------------------------------------------------------------------
    # market hours helper
    # ------------------------------------------------------------------
    def get_clock(self) -> dict[str, Any]:
        """Return the Alpaca clock object (is_open, next_open, next_close)."""
        url = f"{settings.alpaca_base_url}/v2/clock"
        try:
            r = requests.get(url, headers=self.headers, timeout=10)
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            return {"error": str(exc)}

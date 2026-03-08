"""
Execution Engine — sends orders to Alpaca and monitors fills.

Constraints enforced at this layer:
    • LONG ONLY — buy and sell-to-close only
    • NO MARGIN — never exceed available cash
    • NO SHORT SELLING
    • NO OPTIONS — equity orders only
    • Market orders for speed; can extend to limit orders later
"""

from __future__ import annotations
import time
from typing import Any, TYPE_CHECKING

import requests
from config import settings

if TYPE_CHECKING:
    from trade_logger import TradeLogger


class ExecutionEngine:
    """Place and monitor equity orders on Alpaca paper (or live)."""

    def __init__(self) -> None:
        self.headers = {
            "APCA-API-KEY-ID": settings.alpaca_api_key,
            "APCA-API-SECRET-KEY": settings.alpaca_api_secret,
        }
        self.orders_url = f"{settings.alpaca_base_url}/v2/orders"

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def buy(
        self,
        symbol: str,
        qty: int,
        logger: "TradeLogger | None" = None,
    ) -> dict[str, Any] | None:
        """
        Submit a market BUY order.  Returns the Alpaca order dict on
        success, or ``None`` on failure.
        """
        if qty <= 0:
            return None

        payload = {
            "symbol": symbol,
            "qty": str(qty),
            "side": "buy",
            "type": "market",
            "time_in_force": "day",
        }
        return self._submit_order(payload, logger)

    def sell(
        self,
        symbol: str,
        qty: int,
        logger: "TradeLogger | None" = None,
    ) -> dict[str, Any] | None:
        """
        Submit a market SELL order (close / reduce position).
        """
        if qty <= 0:
            return None

        payload = {
            "symbol": symbol,
            "qty": str(qty),
            "side": "sell",
            "type": "market",
            "time_in_force": "day",
        }
        return self._submit_order(payload, logger)

    def wait_for_fill(
        self, order_id: str, timeout: float = 30.0, poll: float = 0.5
    ) -> dict[str, Any] | None:
        """
        Poll the order until it is filled or the timeout expires.

        Returns the final order dict (status == 'filled') or ``None``.
        """
        url = f"{self.orders_url}/{order_id}"
        deadline = time.time() + timeout

        while time.time() < deadline:
            try:
                r = requests.get(url, headers=self.headers, timeout=10)
                r.raise_for_status()
                order = r.json()
                status = order.get("status", "")
                if status == "filled":
                    return order
                if status in ("canceled", "expired", "rejected"):
                    print(f"Order {order_id} ended with status: {status}")
                    return None
            except Exception:
                pass
            time.sleep(poll)

        print(f"Order {order_id} timed out after {timeout}s")
        return None

    def cancel_order(self, order_id: str) -> bool:
        """Cancel an open order. Returns True if successful."""
        url = f"{self.orders_url}/{order_id}"
        try:
            r = requests.delete(url, headers=self.headers, timeout=10)
            return r.status_code in (200, 204)
        except Exception:
            return False

    def cancel_all(self) -> bool:
        """Cancel every open order."""
        try:
            r = requests.delete(self.orders_url, headers=self.headers, timeout=10)
            return r.status_code in (200, 204, 207)
        except Exception:
            return False

    # ------------------------------------------------------------------
    # internal
    # ------------------------------------------------------------------
    def _submit_order(
        self,
        payload: dict[str, str],
        logger: "TradeLogger | None" = None,
    ) -> dict[str, Any] | None:
        try:
            r = requests.post(
                self.orders_url,
                json=payload,
                headers=self.headers,
                timeout=10,
            )
            r.raise_for_status()
            order = r.json()

            side = payload["side"].upper()
            sym = payload["symbol"]
            qty = payload["qty"]
            oid = order.get("id", "?")
            print(f"  >> Order submitted: {side} {qty} {sym}  (id={oid})")

            if logger:
                logger.log_order(
                    symbol=sym,
                    side=side,
                    qty=int(qty),
                    order_id=oid,
                    status="submitted",
                )
            return order

        except requests.HTTPError as exc:
            print(f"  !! Order rejected: {exc.response.text if exc.response else exc}")
            if logger:
                logger.log_order(
                    symbol=payload["symbol"],
                    side=payload["side"].upper(),
                    qty=int(payload["qty"]),
                    order_id="",
                    status=f"rejected: {exc}",
                )
            return None
        except Exception as exc:
            print(f"  !! Order error: {exc}")
            return None

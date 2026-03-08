import requests
from typing import Any
from config import settings


class AlpacaMarketData:
    def __init__(self) -> None:
        self.headers = {
            "APCA-API-KEY-ID": settings.alpaca_api_key,
            "APCA-API-SECRET-KEY": settings.alpaca_api_secret,
        }

    def get_active_symbols(self, limit: int = 100) -> list[str]:
        """
        Fetch tradeable US equity symbols from Alpaca, sorted by volume.
        Uses the /v2/stocks/bars endpoint for the current day, picks the
        top *limit* symbols by trading volume.
        """
        # Step 1: Get all active, tradeable US equities from the trading API
        url = f"{settings.alpaca_base_url}/v2/assets"
        params = {
            "status": "active",
            "asset_class": "us_equity",
        }
        try:
            resp = requests.get(url, headers=self.headers, params=params, timeout=30)
            resp.raise_for_status()
            assets = resp.json()
        except Exception as exc:
            print(f"Error fetching assets: {exc}")
            return []

        # Keep only easily-tradeable symbols (no OTC, must be shortable or at
        # least tradeable, skip symbols with special chars like warrants)
        symbols = [
            a["symbol"]
            for a in assets
            if a.get("tradable")
            and a.get("exchange") in ("NYSE", "NASDAQ", "AMEX", "ARCA", "BATS")
            and "." not in a["symbol"]
            and "-" not in a["symbol"]
        ]

        # Step 2: Pull snapshots in batches and rank by volume
        ranked: list[tuple[str, int]] = []
        batch_size = 200
        for i in range(0, len(symbols), batch_size):
            batch = symbols[i : i + batch_size]
            try:
                snaps = self.get_snapshots(batch)
                for sym, snap in snaps.items():
                    vol = (snap.get("dailyBar") or {}).get("v", 0)
                    ranked.append((sym, int(vol)))
            except Exception:
                continue

        ranked.sort(key=lambda x: x[1], reverse=True)
        return [sym for sym, _ in ranked[:limit]]

    def get_bars(
        self,
        symbols: list[str],
        timeframe: str = "1Day",
        limit: int = 2,
    ) -> dict[str, list[dict[str, Any]]]:
        symbol_str = ",".join(symbols)
        url = f"{settings.alpaca_data_url}/v2/stocks/bars"
        params = {
            "symbols": symbol_str,
            "timeframe": timeframe,
            "limit": limit,
            "adjustment": "raw",
            "feed": "iex",
        }

        response = requests.get(url, headers=self.headers, params=params, timeout=30)
        response.raise_for_status()
        data = response.json()
        return data.get("bars", {})

    def get_snapshots(self, symbols: list[str]) -> dict[str, Any]:
        symbol_str = ",".join(symbols)
        url = f"{settings.alpaca_data_url}/v2/stocks/snapshots"
        params = {"symbols": symbol_str, "feed": "iex"}

        response = requests.get(url, headers=self.headers, params=params, timeout=30)
        response.raise_for_status()
        return response.json()

    def build_market_view(self, symbols: list[str]) -> list[dict[str, Any]]:
        """Build a row per symbol with price, volume, pct_change, and spread_pct.

        spread_pct is the bid-ask spread as a **percentage** of the midpoint
        (e.g. 0.25 means 0.25 %).  This matches the convention used by
        ``settings.max_spread_pct``.
        """
        snapshots = self.get_snapshots(symbols)
        rows: list[dict[str, Any]] = []

        for symbol, snap in snapshots.items():
            latest_trade = snap.get("latestTrade") or {}
            daily_bar = snap.get("dailyBar") or {}
            prev_daily_bar = snap.get("prevDailyBar") or {}
            latest_quote = snap.get("latestQuote") or {}

            price = latest_trade.get("p")
            volume = daily_bar.get("v")
            today_close = daily_bar.get("c")
            prev_close = prev_daily_bar.get("c")

            if price is None or volume is None or today_close is None or prev_close in (None, 0):
                continue

            pct_change = ((today_close - prev_close) / prev_close) * 100.0

            # Compute bid-ask spread as a percentage of the mid-price.
            # If quote data is missing the field stays None and the
            # scanner's spread gate is skipped (safe default).
            spread_pct = None
            bid = latest_quote.get("bp")
            ask = latest_quote.get("ap")
            if bid and ask and bid > 0 and ask > 0:
                mid = (bid + ask) / 2.0
                spread_pct = ((ask - bid) / mid) * 100.0

            row: dict[str, Any] = {
                "symbol": symbol,
                "price": float(price),
                "volume": int(volume),
                "pct_change": float(pct_change),
            }
            if spread_pct is not None:
                row["spread_pct"] = round(spread_pct, 4)
            rows.append(row)

        return rows
"""
Scanner — selects halal momentum candidates with strict filters.

Filters (all must pass):
    • min_price, min_volume, min_dollar_volume
    • positive momentum between min_pct_change and max_pct_change
    • spread_pct ≤ max_spread_pct  (if quote data available)
    • halal status == "compliant" (not review_required)

Scoring penalises overextended movers so they don't dominate the top of the list.
"""

from typing import Any
from config import settings
from market_data import AlpacaMarketData
from halal_data import HalalData, COMPLIANT


class HalalScanner:
    def __init__(self) -> None:
        self.market = AlpacaMarketData()
        self.halal = HalalData()

    # ------------------------------------------------------------------
    # pre-filters (all must pass)
    # ------------------------------------------------------------------
    def basic_filter(self, stock: dict[str, Any]) -> bool:
        price = stock.get("price", 0)
        volume = stock.get("volume", 0)
        pct = stock.get("pct_change", 0.0)

        # Price floor
        if price < settings.min_price:
            return False

        # Volume floor
        if volume < settings.min_volume:
            return False

        # Dollar-volume floor
        dollar_vol = price * volume
        if dollar_vol < settings.min_dollar_volume:
            return False

        # Positive momentum only (long-only strategy)
        if pct < settings.min_pct_change:
            return False

        # Reject extreme movers — likely news-driven or unstable
        if pct > settings.max_pct_change:
            return False

        # Spread check (if quote data is available)
        spread_pct = stock.get("spread_pct")
        if spread_pct is not None and spread_pct > settings.max_spread_pct:
            return False

        return True

    # ------------------------------------------------------------------
    # scoring — penalise overextension
    # ------------------------------------------------------------------
    @staticmethod
    def score_stock(stock: dict[str, Any]) -> float:
        """
        Score that balances momentum with volume, but dampens
        the contribution of very high pct_change so overextended
        names don't dominate the list.
        """
        pct = stock.get("pct_change", 0.0)
        vol_m = stock.get("volume", 0) / 1_000_000

        # Dampen momentum contribution: linear up to 5%, then sqrt above
        if pct <= 5.0:
            mom_score = pct
        else:
            mom_score = 5.0 + (pct - 5.0) ** 0.5

        return 0.6 * mom_score + 0.4 * min(vol_m, 10.0)

    # ------------------------------------------------------------------
    # main scan
    # ------------------------------------------------------------------
    def scan(self, symbols: list[str]) -> list[dict[str, Any]]:
        market_rows = self.market.build_market_view(symbols)

        filtered = [row for row in market_rows if self.basic_filter(row)]

        halal_candidates: list[dict[str, Any]] = []
        for row in filtered:
            try:
                status, screening_data = self.halal.is_halal(row["symbol"])
            except Exception as exc:
                print(f"Halal check failed for {row['symbol']}: {exc}")
                continue

            # Only COMPLIANT stocks may proceed — review_required is blocked
            if status != COMPLIANT:
                continue

            row["halal_status"] = status
            row["screening"] = screening_data
            row["score"] = self.score_stock(row)
            halal_candidates.append(row)

        ranked = sorted(halal_candidates, key=lambda x: x["score"], reverse=True)
        return ranked[: settings.max_candidates]

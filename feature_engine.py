"""
Feature Engine — computes indicators and applies hard safety gates.

Hard rejection gates for long entries:
    • momentum_5m  must be > 0
    • momentum_15m must be > 0
    • price must be > VWAP
    • price must be > SMA-10
    • volatility_pct must be ≤ max_volatility_pct
    • vwap_distance_pct must be ≤ max_vwap_stretch_pct

If any gate fails the candidate is removed from the pipeline.
"""

import logging
from typing import Any
import requests
from config import settings

_log = logging.getLogger("trabot")


class FeatureEngine:
    """Compute features for a list of stock snapshots and gate out unsafe names."""

    def __init__(self) -> None:
        self.headers = {
            "APCA-API-KEY-ID": settings.alpaca_api_key,
            "APCA-API-SECRET-KEY": settings.alpaca_api_secret,
        }

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def enrich(self, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        Add ``features`` dict to each candidate.
        Candidates that fail hard safety gates are **removed** from the list.
        """
        if not candidates:
            return candidates

        symbols = [c["symbol"] for c in candidates]
        snapshots = self._get_snapshots(symbols)
        bars_20d = self._get_daily_bars(symbols, limit=20)
        bars_intraday = self._get_intraday_bars(symbols, limit=16)

        passed: list[dict[str, Any]] = []

        for row in candidates:
            sym = row["symbol"]
            snap = snapshots.get(sym, {})
            daily_bars = bars_20d.get(sym, [])
            minute_bars = bars_intraday.get(sym, [])

            features = self._compute(row, snap, daily_bars, minute_bars)
            row["features"] = features

            # --- hard safety gates -----------------------------------
            rejection = self._check_gates(sym, row["price"], features)
            if rejection:
                _log.debug(f"GATE REJECT {sym}: {rejection}")
                continue

            passed.append(row)

        return passed

    # ------------------------------------------------------------------
    # hard safety gates
    # ------------------------------------------------------------------
    def _check_gates(
        self, symbol: str, price: float, f: dict[str, float]
    ) -> str | None:
        """Return rejection reason string, or ``None`` if all gates pass."""

        if f.get("momentum_5m", 0.0) <= 0:
            return "momentum_5m <= 0"

        if f.get("momentum_15m", 0.0) <= 0:
            return "momentum_15m <= 0"

        vwap = f.get("vwap", 0.0)
        if vwap > 0 and price <= vwap:
            return f"price {price:.2f} <= VWAP {vwap:.2f}"

        sma10 = f.get("sma10", 0.0)
        if sma10 > 0 and price <= sma10:
            return f"price {price:.2f} <= SMA10 {sma10:.2f}"

        vol = f.get("volatility_pct", 0.0)
        if vol > settings.max_volatility_pct:
            return f"volatility {vol:.2f}% > max {settings.max_volatility_pct}%"

        vwap_dist = abs(f.get("vwap_distance_pct", 0.0))
        if vwap_dist > settings.max_vwap_stretch_pct:
            return f"VWAP stretch {vwap_dist:.2f}% > max {settings.max_vwap_stretch_pct}%"

        return None

    # ------------------------------------------------------------------
    # feature computation
    # ------------------------------------------------------------------
    def _compute(
        self,
        row: dict[str, Any],
        snap: dict[str, Any],
        daily_bars: list[dict[str, Any]],
        minute_bars: list[dict[str, Any]],
    ) -> dict[str, float]:

        features: dict[str, float] = {}

        # --- momentum ------------------------------------------------
        features["momentum_pct"] = row.get("pct_change", 0.0)

        if len(minute_bars) >= 5:
            c5 = minute_bars[-5].get("c", row["price"])
            features["momentum_5m"] = _pct(c5, row["price"])
        else:
            features["momentum_5m"] = 0.0

        if len(minute_bars) >= 15:
            c15 = minute_bars[-15].get("c", row["price"])
            features["momentum_15m"] = _pct(c15, row["price"])
        else:
            features["momentum_15m"] = 0.0

        # --- relative volume -----------------------------------------
        avg_vol = _average_volume(daily_bars)
        today_vol = row.get("volume", 0)
        features["volume_ratio"] = (today_vol / avg_vol) if avg_vol else 0.0

        # --- VWAP distance -------------------------------------------
        vwap = self._calc_vwap(minute_bars)
        if vwap and vwap > 0:
            features["vwap_distance_pct"] = ((row["price"] - vwap) / vwap) * 100.0
        else:
            features["vwap_distance_pct"] = 0.0
        features["vwap"] = vwap or 0.0

        # --- volatility (intraday high-low range / open) -------------
        daily_bar = snap.get("dailyBar") or {}
        high = daily_bar.get("h", 0)
        low = daily_bar.get("l", 0)
        open_ = daily_bar.get("o", 0)
        if open_ > 0:
            features["volatility_pct"] = ((high - low) / open_) * 100.0
        else:
            features["volatility_pct"] = 0.0

        # --- SMA trend -----------------------------------------------
        if len(daily_bars) >= 10:
            sma10 = sum(b.get("c", 0) for b in daily_bars[-10:]) / 10
            features["sma10"] = sma10
            features["price_vs_sma10_pct"] = (
                ((row["price"] - sma10) / sma10) * 100.0 if sma10 else 0.0
            )
        else:
            features["sma10"] = 0.0
            features["price_vs_sma10_pct"] = 0.0

        if len(daily_bars) >= 20:
            sma20 = sum(b.get("c", 0) for b in daily_bars[-20:]) / 20
            features["sma20"] = sma20
        else:
            features["sma20"] = 0.0

        return features

    # ------------------------------------------------------------------
    # VWAP helper
    # ------------------------------------------------------------------
    @staticmethod
    def _calc_vwap(minute_bars: list[dict[str, Any]]) -> float:
        cum_tpv = 0.0
        cum_vol = 0.0
        for bar in minute_bars:
            h = bar.get("h", 0)
            l = bar.get("l", 0)
            c = bar.get("c", 0)
            v = bar.get("v", 0)
            tp = (h + l + c) / 3.0
            cum_tpv += tp * v
            cum_vol += v
        return cum_tpv / cum_vol if cum_vol else 0.0

    # ------------------------------------------------------------------
    # data helpers
    # ------------------------------------------------------------------
    def _get_snapshots(self, symbols: list[str]) -> dict[str, Any]:
        url = f"{settings.alpaca_data_url}/v2/stocks/snapshots"
        params = {"symbols": ",".join(symbols), "feed": "iex"}
        try:
            r = requests.get(url, headers=self.headers, params=params, timeout=30)
            r.raise_for_status()
            return r.json()
        except Exception:
            return {}

    def _get_daily_bars(
        self, symbols: list[str], limit: int = 20
    ) -> dict[str, list[dict[str, Any]]]:
        return self._get_bars(symbols, timeframe="1Day", limit=limit)

    def _get_intraday_bars(
        self, symbols: list[str], limit: int = 16
    ) -> dict[str, list[dict[str, Any]]]:
        return self._get_bars(symbols, timeframe="1Min", limit=limit)

    def _get_bars(
        self, symbols: list[str], timeframe: str, limit: int
    ) -> dict[str, list[dict[str, Any]]]:
        url = f"{settings.alpaca_data_url}/v2/stocks/bars"
        all_bars: dict[str, list[dict[str, Any]]] = {}
        batch_size = 200
        for i in range(0, len(symbols), batch_size):
            batch = symbols[i : i + batch_size]
            params = {
                "symbols": ",".join(batch),
                "timeframe": timeframe,
                "limit": limit,
                "adjustment": "raw",
                "feed": "iex",
            }
            try:
                r = requests.get(url, headers=self.headers, params=params, timeout=30)
                r.raise_for_status()
                data = r.json().get("bars", {})
                all_bars.update(data)
            except Exception:
                continue
        return all_bars


# ------------------------------------------------------------------
# pure helper functions
# ------------------------------------------------------------------
def _pct(old: float, new: float) -> float:
    if old == 0:
        return 0.0
    return ((new - old) / old) * 100.0


def _average_volume(daily_bars: list[dict[str, Any]]) -> float:
    if not daily_bars:
        return 0.0
    total = sum(b.get("v", 0) for b in daily_bars)
    return total / len(daily_bars)

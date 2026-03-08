"""
Alpha Model — predicts the probability of a profitable move.

Conservative settings:
    • min_probability defaults to 0.65 (raised from 0.50)
    • Fewer, higher-quality signals are preferred
    • Accepted signals are logged with full feature values for debugging
"""

from __future__ import annotations
import logging
from typing import Any

_log = logging.getLogger("trabot")


class AlphaModel:
    """Score halal candidates and predict probability of upward move."""

    def __init__(self, min_probability: float = 0.65) -> None:
        self.min_probability = min_probability

        self._weights: dict[str, float] = {
            "momentum_pct": 0.15,
            "momentum_5m": 0.15,
            "momentum_15m": 0.10,
            "volume_ratio": 0.20,
            "vwap_distance_pct": 0.15,
            "volatility_pct": 0.05,
            "price_vs_sma10_pct": 0.20,
        }

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def predict(self, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        Score candidates, keep only those ≥ ``min_probability``.
        Logs accepted signals with their feature breakdown.
        """
        scored: list[dict[str, Any]] = []

        for row in candidates:
            features = row.get("features", {})
            prob = self._score(features)
            row["probability_up"] = round(prob, 4)

            if prob >= self.min_probability:
                scored.append(row)
                # Log the accepted signal with full feature values
                feat_str = "  ".join(
                    f"{k}={features.get(k, 0):.3f}" for k in self._weights
                )
                _log.debug(
                    f"ALPHA ACCEPT {row.get('symbol')} "
                    f"prob={prob:.4f}  {feat_str}"
                )
            else:
                _log.debug(
                    f"ALPHA REJECT {row.get('symbol')} prob={prob:.4f} "
                    f"(below {self.min_probability})"
                )

        scored.sort(key=lambda r: r["probability_up"], reverse=True)
        return scored

    # ------------------------------------------------------------------
    # scoring
    # ------------------------------------------------------------------
    def _score(self, features: dict[str, float]) -> float:
        raw = 0.0
        for feat_name, weight in self._weights.items():
            val = features.get(feat_name, 0.0)
            norm = self._normalize(feat_name, val)
            raw += norm * weight
        return max(0.0, min(1.0, raw))

    @staticmethod
    def _normalize(name: str, value: float) -> float:
        if name in ("momentum_pct", "momentum_5m", "momentum_15m"):
            return _sigmoid(value, centre=0.0, scale=3.0)
        if name == "volume_ratio":
            return _sigmoid(value, centre=2.0, scale=1.5)
        if name == "vwap_distance_pct":
            return _sigmoid(value, centre=0.0, scale=1.5)
        if name == "volatility_pct":
            return _sigmoid(-abs(value) + 3.0, centre=0.0, scale=2.0)
        if name == "price_vs_sma10_pct":
            return _sigmoid(value, centre=0.0, scale=3.0)
        return 0.5


def _sigmoid(x: float, centre: float = 0.0, scale: float = 1.0) -> float:
    import math
    try:
        return 1.0 / (1.0 + math.exp(-(x - centre) / scale))
    except OverflowError:
        return 0.0 if x < centre else 1.0

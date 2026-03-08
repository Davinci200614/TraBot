"""
Financial ratio rules for Shariah compliance screening.

Fail-safe principles:
    • All ratio checks must explicitly distinguish between
      "passed", "failed", and "unknown / insufficient data".
    • Ratios are split into two tiers:
        CORE   — debt_ratio, receivables_ratio.  These use total_assets
                 as denominator which is always available in SEC XBRL.
                 If a core ratio is unknown → review_required.
        SUPPLEMENTARY — cash_ratio (needs market_cap or total_assets),
                 interest_income_ratio (line item often absent for
                 non-financial firms), non_permissible_income_ratio
                 (Shariah concept, never in SEC filings).
                 If a supplementary ratio CAN be computed and FAILS →
                 non-compliant.  If it cannot be computed → no penalty
                 (the business screen + core ratios provide protection).
    • market_cap is never in SEC XBRL (it is price × shares).
      All denominators fall back to total_assets when market_cap is
      unavailable.  This is the accepted fallback in Shariah screening.
"""

from typing import Dict, Optional
from dataclasses import dataclass


@dataclass
class RatioThresholds:
    max_debt_ratio: float = 0.33
    max_cash_ratio: float = 0.33
    max_receivables_ratio: float = 0.45
    max_interest_income_ratio: float = 0.05
    max_non_permissible_income_ratio: float = 0.05


# Ratios whose unknowns block trading (always computable from SEC data)
_CORE_RATIOS = {"debt_ratio", "receivables_ratio"}

# Ratios that are checked if data exists but don't block when missing
_SUPPLEMENTARY_RATIOS = {
    "cash_ratio",
    "interest_income_ratio",
    "non_permissible_income_ratio",
}


class RatioRules:
    """Financial ratio screening rules for Shariah compliance."""

    def __init__(self, thresholds: Optional[RatioThresholds] = None) -> None:
        self.thresholds = thresholds or RatioThresholds()

    # ------------------------------------------------------------------
    # Individual ratio calculators
    # ------------------------------------------------------------------
    def calculate_debt_ratio(self, fd: Dict) -> Optional[float]:
        total_debt = fd.get("total_debt")
        if total_debt is None:
            return None
        denom = fd.get("market_cap") or fd.get("total_assets")
        if not denom or denom <= 0:
            return None
        return total_debt / denom

    def calculate_cash_ratio(self, fd: Dict) -> Optional[float]:
        cash = fd.get("cash")
        if cash is None:
            return None
        securities = fd.get("interest_bearing_securities") or 0
        # Fall back to total_assets when market_cap is unavailable
        denom = fd.get("market_cap") or fd.get("total_assets")
        if not denom or denom <= 0:
            return None
        return (cash + securities) / denom

    def calculate_receivables_ratio(self, fd: Dict) -> Optional[float]:
        receivables = fd.get("accounts_receivable")
        if receivables is None:
            return None
        total_assets = fd.get("total_assets")
        if not total_assets or total_assets <= 0:
            return None
        return receivables / total_assets

    def calculate_interest_income_ratio(self, fd: Dict) -> Optional[float]:
        interest_income = fd.get("interest_income")
        if interest_income is None:
            return None
        revenue = fd.get("revenue")
        if not revenue or revenue <= 0:
            return None
        return interest_income / revenue

    def calculate_non_permissible_income_ratio(self, fd: Dict) -> Optional[float]:
        """
        If the field is explicitly ``None`` (not present in SEC data) we
        return ``None`` — meaning *unknown*.  We never assume 0.
        """
        npi = fd.get("non_permissible_income")
        if npi is None:
            return None  # unknown — do NOT assume 0
        revenue = fd.get("revenue")
        if not revenue or revenue <= 0:
            return None
        return npi / revenue

    # ------------------------------------------------------------------
    # Aggregate check
    # ------------------------------------------------------------------
    def check_all_ratios(self, financial_data: Dict) -> Dict:
        """
        Check all ratios.  Return dict with:
            is_compliant   : bool — True when all computable ratios pass
                             AND no *core* ratio is unknown.
            review_required: bool — True if any core ratio is unknown.
            checks         : dict — per-ratio breakdown
            failed_checks  : list — ratios that exceed thresholds
            unknown_checks : list — ratios that could not be computed
        """
        specs = [
            ("debt_ratio", self.calculate_debt_ratio, self.thresholds.max_debt_ratio),
            ("cash_ratio", self.calculate_cash_ratio, self.thresholds.max_cash_ratio),
            ("receivables_ratio", self.calculate_receivables_ratio, self.thresholds.max_receivables_ratio),
            ("interest_income_ratio", self.calculate_interest_income_ratio, self.thresholds.max_interest_income_ratio),
            ("non_permissible_income_ratio", self.calculate_non_permissible_income_ratio, self.thresholds.max_non_permissible_income_ratio),
        ]

        checks: Dict = {}
        failed: list[str] = []
        unknown: list[str] = []

        for name, calc_fn, threshold in specs:
            value = calc_fn(financial_data)
            if value is None:
                checks[name] = {"value": None, "threshold": threshold, "passed": None}
                unknown.append(name)
            else:
                passed = value <= threshold
                checks[name] = {"value": round(value, 6), "threshold": threshold, "passed": passed}
                if not passed:
                    failed.append(name)

        # --- Determine compliance ---
        # Core unknowns block trading; supplementary unknowns do not.
        core_unknowns = [u for u in unknown if u in _CORE_RATIOS]
        has_core_unknowns = len(core_unknowns) > 0
        all_computable_passed = len(failed) == 0

        # Compliant when all computable ratios pass AND core ratios are known
        is_compliant = all_computable_passed and not has_core_unknowns

        return {
            "is_compliant": is_compliant,
            "review_required": has_core_unknowns,
            "checks": checks,
            "failed_checks": failed,
            "unknown_checks": unknown,
            "core_unknowns": core_unknowns,
            "summary": self._summary(checks, failed, unknown, core_unknowns),
        }

    # ------------------------------------------------------------------
    # compliance score
    # ------------------------------------------------------------------
    def get_compliance_score(self, financial_data: Dict) -> float:
        results = self.check_all_ratios(financial_data)
        checks = results["checks"]
        scores: list[float] = []
        for name, c in checks.items():
            val = c["value"]
            thr = c["threshold"]
            if val is None:
                # Core unknowns penalise heavily; supplementary unknowns
                # get a neutral mid-score so they don't drag the total.
                scores.append(0.0 if name in _CORE_RATIOS else 0.5)
            elif val <= thr:
                scores.append(1.0)
            else:
                scores.append(max(0.0, thr / val) if val > 0 else 0.0)
        return sum(scores) / len(scores) if scores else 0.0

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _summary(
        checks: Dict,
        failed: list[str],
        unknown: list[str],
        core_unknowns: list[str],
    ) -> str:
        total = len(checks)
        passed = sum(1 for c in checks.values() if c["passed"] is True)
        parts = [f"Passed {passed}/{total} ratio checks."]
        if failed:
            parts.append(f"Failed: {', '.join(failed)}.")
        if core_unknowns:
            parts.append(f"Core unknowns (blocking): {', '.join(core_unknowns)}.")
        supp_unknowns = [u for u in unknown if u not in _CORE_RATIOS]
        if supp_unknowns:
            parts.append(f"Supplementary unknowns (non-blocking): {', '.join(supp_unknowns)}.")
        return " ".join(parts)

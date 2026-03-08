"""
Business activity rules for Shariah compliance.

Fail-safe principle:
    If no business description or industry data is available,
    the stock MUST be classified as ``review_required`` — never ``compliant``.
"""

from typing import Dict, Set
from enum import Enum


class BusinessCategory(Enum):
    PERMISSIBLE = "permissible"
    NON_PERMISSIBLE = "non_permissible"
    QUESTIONABLE = "questionable"
    UNKNOWN = "unknown"


# SIC-code ranges that are clearly non-permissible.
# These are matched against 2-digit SIC prefixes when available.
_PROHIBITED_SIC_PREFIXES: set[str] = {
    "21",  # Tobacco
    "60",  # Depository institutions (conventional banking)
    "61",  # Non-depository credit
    "62",  # Brokers / dealers (conventional finance)
    "63",  # Insurance carriers
    "64",  # Insurance agents
    "79",  # Amusement / recreation — includes casinos & gambling
}


class BusinessRules:
    """Shariah compliance rules for business activities."""

    def __init__(self) -> None:
        self.prohibited_industries: set[str] = {
            "alcohol",
            "gambling",
            "casino",
            "lottery",
            "adult entertainment",
            "pornography",
            "tobacco",
            "conventional banking",
            "conventional insurance",
            "pork",
            "weapons",
            "defense contractors",
            "cannabis",
            "marijuana",
        }

        self.questionable_industries: set[str] = {
            "entertainment",
            "hotels",
            "restaurants",
            "media",
            "advertising",
        }

        self.prohibited_keywords: set[str] = {
            "alcohol", "alcoholic", "beer", "wine", "liquor", "spirits",
            "casino", "gambling", "lottery", "gaming",
            "tobacco", "cigarette", "cigar",
            "pork", "bacon", "ham",
            "interest-based", "conventional bank", "conventional insurance",
            "adult", "pornographic",
            "weapon", "ammunition", "military equipment",
            "cannabis", "marijuana", "thc",
        }

    # ------------------------------------------------------------------
    # primary API
    # ------------------------------------------------------------------
    def check_business_activity(
        self,
        business_description: str,
        industry: str = "",
        sic_code: str = "",
    ) -> Dict:
        """
        Return compliance result dict.

        FAIL-SAFE: if *both* ``business_description`` and ``industry`` are
        empty/missing AND no SIC code is available, the result is
        ``review_required = True`` and ``is_compliant = False``.
        """
        desc = (business_description or "").strip().lower()
        ind = (industry or "").strip().lower()
        sic = (sic_code or "").strip()

        has_text = bool(desc) or bool(ind) or bool(sic)

        # --- 1. If we have NO textual info at all → review_required ---
        if not has_text:
            return {
                "is_compliant": False,
                "category": BusinessCategory.UNKNOWN.value,
                "reasons": ["No business description or industry available"],
                "review_required": True,
            }

        # --- 2. SIC-code hard block -----------------------------------
        if sic and sic[:2] in _PROHIBITED_SIC_PREFIXES:
            return {
                "is_compliant": False,
                "category": BusinessCategory.NON_PERMISSIBLE.value,
                "reasons": [f"SIC code {sic} falls in prohibited sector"],
                "review_required": False,
            }

        # --- 3. Keyword scan ------------------------------------------
        found_keywords: list[str] = []
        for kw in self.prohibited_keywords:
            if kw in desc or kw in ind:
                found_keywords.append(kw)

        # --- 4. Industry classification --------------------------------
        category = self._categorize_industry(ind)

        is_compliant = True
        reasons: list[str] = []

        if found_keywords:
            is_compliant = False
            reasons.append(f"Prohibited keywords: {', '.join(found_keywords)}")

        if category == BusinessCategory.NON_PERMISSIBLE:
            is_compliant = False
            reasons.append(f"Industry '{industry}' is non-permissible")

        review_required = category in (
            BusinessCategory.QUESTIONABLE,
            BusinessCategory.UNKNOWN,
        )

        return {
            "is_compliant": is_compliant,
            "category": category.value,
            "reasons": reasons,
            "review_required": review_required,
        }

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _categorize_industry(self, industry: str) -> BusinessCategory:
        if not industry:
            return BusinessCategory.UNKNOWN
        for prohibited in self.prohibited_industries:
            if prohibited in industry:
                return BusinessCategory.NON_PERMISSIBLE
        for questionable in self.questionable_industries:
            if questionable in industry:
                return BusinessCategory.QUESTIONABLE
        # We have a real industry string that is not prohibited → permissible
        return BusinessCategory.PERMISSIBLE

    def check_revenue_sources(self, revenue_breakdown: Dict[str, float]) -> Dict:
        total_revenue = sum(revenue_breakdown.values())
        non_permissible_revenue = 0.0
        non_permissible_sources: list[str] = []

        for source, amount in revenue_breakdown.items():
            if not self._is_permissible_revenue_source(source):
                non_permissible_revenue += amount
                non_permissible_sources.append(source)

        ratio = non_permissible_revenue / total_revenue if total_revenue > 0 else 0.0

        return {
            "is_compliant": ratio < 0.05,
            "non_permissible_ratio": ratio,
            "non_permissible_sources": non_permissible_sources,
            "total_revenue": total_revenue,
            "non_permissible_revenue": non_permissible_revenue,
        }

    def _is_permissible_revenue_source(self, source: str) -> bool:
        source_lower = source.lower()
        return not any(kw in source_lower for kw in self.prohibited_keywords)

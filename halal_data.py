"""
Halal stock screening — 3-state output.

Classification:
    compliant       — passed business AND ratio screens with full data
    non_compliant   — explicitly failed a screen
    review_required — missing data prevents a definitive ruling

The trading bot may only trade symbols classified ``compliant``.
"""

from typing import Any, Tuple
from halal_screener.sec_loader import SECLoader
from halal_screener.business_rules import BusinessRules
from halal_screener.ratio_rules import RatioRules, RatioThresholds


# The three possible classification states
COMPLIANT = "compliant"
NON_COMPLIANT = "non_compliant"
REVIEW_REQUIRED = "review_required"


class HalalData:
    """Screens stocks for Shariah compliance using SEC filings and rule-based checks."""

    def __init__(self) -> None:
        self.sec_loader = SECLoader()
        self.business_rules = BusinessRules()
        self.ratio_rules = RatioRules()

    def classify(self, symbol: str) -> Tuple[str, dict[str, Any]]:
        """
        Classify a symbol as compliant / non_compliant / review_required.

        Returns:
            (status_string, details_dict)
        """
        details: dict[str, Any] = {"symbol": symbol, "status": REVIEW_REQUIRED}

        # 1. Fetch financial data from SEC ----------------------------
        financial_data = self.sec_loader.get_financial_data(symbol)
        if not financial_data:
            details["fail_reason"] = "no_sec_data"
            details["status"] = REVIEW_REQUIRED
            return REVIEW_REQUIRED, details

        details["financial_data"] = financial_data

        # 2. Business-activity screen ---------------------------------
        #    Pass real entity name and SIC from SEC — not empty strings.
        entity_name = financial_data.get("entity_name", "")
        sic_code = financial_data.get("sic_code", "")
        sic_description = financial_data.get("sic_description", "")

        business_result = self.business_rules.check_business_activity(
            business_description=entity_name,
            industry=sic_description,
            sic_code=sic_code,
        )
        details["business_check"] = business_result

        if not business_result["is_compliant"]:
            if business_result.get("review_required"):
                details["fail_reason"] = "business_review_required"
                details["status"] = REVIEW_REQUIRED
                return REVIEW_REQUIRED, details
            details["fail_reason"] = "business_activity"
            details["status"] = NON_COMPLIANT
            return NON_COMPLIANT, details

        # If the business screen itself asked for review, honour that
        if business_result.get("review_required"):
            details["fail_reason"] = "business_questionable"
            details["status"] = REVIEW_REQUIRED
            return REVIEW_REQUIRED, details

        # 3. Financial-ratio screen -----------------------------------
        ratio_result = self.ratio_rules.check_all_ratios(financial_data)
        details["ratio_check"] = ratio_result

        if not ratio_result["is_compliant"]:
            if ratio_result.get("review_required"):
                details["fail_reason"] = "ratio_data_missing"
                details["status"] = REVIEW_REQUIRED
                return REVIEW_REQUIRED, details
            details["fail_reason"] = "financial_ratios"
            details["status"] = NON_COMPLIANT
            return NON_COMPLIANT, details

        # 4. All clear ------------------------------------------------
        details["compliance_score"] = self.ratio_rules.get_compliance_score(
            financial_data
        )
        details["status"] = COMPLIANT
        return COMPLIANT, details

    # Backwards-compatible convenience alias
    def is_halal(self, symbol: str) -> Tuple[str, dict[str, Any]]:
        """Alias for ``classify()``.  Returns ``(status, details)``."""
        return self.classify(symbol)

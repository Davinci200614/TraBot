"""
SEC data loader — fetches financial information from EDGAR.

Fail-safe principles:
    • Missing numeric fields are set to ``None`` (not 0) so downstream
      code can distinguish "zero" from "not reported".
    • Company metadata (SIC code, entity name) is surfaced so the business
      screener can use real data rather than empty strings.
"""

import requests
from typing import Dict, Optional


class SECLoader:
    """Loads financial data from SEC EDGAR database."""

    def __init__(self, user_agent: str = "TraBot halal-screener@example.com") -> None:
        self.user_agent = user_agent
        self.base_url = "https://data.sec.gov"
        self.headers = {"User-Agent": user_agent}
        self._ticker_to_cik: Dict[str, str] = {}
        self._ticker_to_sic: Dict[str, str] = {}
        self._ticker_to_name: Dict[str, str] = {}
        self._load_ticker_map()

    # ------------------------------------------------------------------
    # ticker map
    # ------------------------------------------------------------------
    def _load_ticker_map(self) -> None:
        """Download SEC company-tickers file; build ticker → CIK / SIC maps."""
        try:
            url = "https://www.sec.gov/files/company_tickers.json"
            resp = requests.get(url, headers=self.headers, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            for entry in data.values():
                tick = entry.get("ticker", "").upper()
                cik = str(entry.get("cik_str", ""))
                name = entry.get("title", "")
                if tick and cik:
                    self._ticker_to_cik[tick] = cik
                    self._ticker_to_name[tick] = name
        except Exception as e:
            print(f"Warning: could not load SEC ticker map: {e}")

    def get_company_cik(self, ticker: str) -> Optional[str]:
        cik = self._ticker_to_cik.get(ticker.upper())
        if not cik:
            print(f"Could not find CIK for {ticker}")
        return cik

    def get_company_name(self, ticker: str) -> str:
        return self._ticker_to_name.get(ticker.upper(), "")

    # ------------------------------------------------------------------
    # company facts
    # ------------------------------------------------------------------
    def get_company_facts(self, cik: str) -> Optional[Dict]:
        try:
            cik_padded = str(cik).zfill(10)
            url = f"{self.base_url}/api/xbrl/companyfacts/CIK{cik_padded}.json"
            resp = requests.get(url, headers=self.headers, timeout=30)
            if resp.status_code == 200:
                return resp.json()
            return None
        except Exception as e:
            print(f"Error fetching facts for CIK {cik}: {e}")
            return None

    def get_company_submissions(self, cik: str) -> Optional[Dict]:
        """Fetch the submissions JSON which contains SIC code, industry, etc."""
        try:
            cik_padded = str(cik).zfill(10)
            url = f"{self.base_url}/submissions/CIK{cik_padded}.json"
            resp = requests.get(url, headers=self.headers, timeout=30)
            if resp.status_code == 200:
                return resp.json()
            return None
        except Exception as e:
            print(f"Error fetching submissions for CIK {cik}: {e}")
            return None

    # ------------------------------------------------------------------
    # metric extraction
    # ------------------------------------------------------------------
    def extract_financial_metrics(self, facts: Dict, ticker: str = "") -> Dict:
        """
        Extract key financial metrics.

        Fields that cannot be found are set to ``None`` so callers can
        distinguish "not reported" from "reported as zero".
        """
        metrics: Dict = {
            "total_debt": None,
            "total_assets": None,
            "market_cap": None,
            "revenue": None,
            "interest_income": None,
            "total_liabilities": None,
            "non_permissible_income": None,   # explicitly None = unknown
            "cash": None,
            "accounts_receivable": None,
            "interest_bearing_securities": None,
            "sic_code": "",
            "entity_name": "",
        }

        # Entity-level metadata
        entity_info = facts.get("entityName", "")
        metrics["entity_name"] = entity_info

        # SIC code is in the SEC submissions endpoint, not companyfacts.
        # We'll try to pull it from the facts wrapper if present, but it
        # typically isn't — the business-rules layer must handle absence.
        metrics["sic_code"] = facts.get("sic", "")

        try:
            us_gaap = facts.get("facts", {}).get("us-gaap", {})

            # --- Debt ---
            for key in ("LongTermDebt", "LongTermDebtNoncurrent", "DebtCurrent"):
                if key in us_gaap:
                    val = self._get_latest_value(us_gaap[key])
                    if val is not None:
                        metrics["total_debt"] = val
                        break

            # --- Assets ---
            if "Assets" in us_gaap:
                metrics["total_assets"] = self._get_latest_value(us_gaap["Assets"])

            # --- Revenues ---
            for key in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"):
                if key in us_gaap:
                    val = self._get_latest_value(us_gaap[key])
                    if val is not None:
                        metrics["revenue"] = val
                        break

            # --- Liabilities ---
            if "Liabilities" in us_gaap:
                metrics["total_liabilities"] = self._get_latest_value(us_gaap["Liabilities"])

            # --- Interest income ---
            for key in (
                "InterestIncome",
                "InterestAndDividendIncome",
                "InvestmentIncome",
                "InterestIncomeOperating",
                "InterestAndOtherIncome",
                "InterestIncomeExpenseNet",
                "InvestmentIncomeInterest",
                "InterestIncomeOther",
            ):
                if key in us_gaap:
                    val = self._get_latest_value(us_gaap[key])
                    if val is not None:
                        metrics["interest_income"] = val
                        break

            # --- Cash ---
            for key in (
                "CashAndCashEquivalentsAtCarryingValue",
                "Cash",
                "CashCashEquivalentsAndShortTermInvestments",
                "CashAndDueFromBanks",
            ):
                if key in us_gaap:
                    val = self._get_latest_value(us_gaap[key])
                    if val is not None:
                        metrics["cash"] = val
                        break

            # --- Accounts receivable ---
            for key in (
                "AccountsReceivableNetCurrent",
                "AccountsReceivableNet",
                "ReceivablesNetCurrent",
                "TradeAndOtherReceivablesNetCurrent",
            ):
                if key in us_gaap:
                    val = self._get_latest_value(us_gaap[key])
                    if val is not None:
                        metrics["accounts_receivable"] = val
                        break

            # --- Interest-bearing securities / short-term investments ---
            for key in (
                "ShortTermInvestments",
                "MarketableSecuritiesCurrent",
                "AvailableForSaleSecuritiesCurrent",
                "HeldToMaturitySecurities",
                "TradingSecurities",
            ):
                if key in us_gaap:
                    val = self._get_latest_value(us_gaap[key])
                    if val is not None:
                        metrics["interest_bearing_securities"] = val
                        break

        except Exception as e:
            print(f"Error extracting metrics: {e}")

        return metrics

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _get_latest_value(self, metric_data: Dict) -> Optional[float]:
        """Return the most recent reported USD value, or ``None``."""
        try:
            units = metric_data.get("units", {})
            if "USD" in units:
                values = units["USD"]
                if values:
                    sorted_vals = sorted(values, key=lambda x: x.get("end", ""), reverse=True)
                    return float(sorted_vals[0].get("val", 0))
            for unit_type, values in units.items():
                if values:
                    sorted_vals = sorted(values, key=lambda x: x.get("end", ""), reverse=True)
                    return float(sorted_vals[0].get("val", 0))
        except Exception as e:
            print(f"Error getting latest value: {e}")
        return None

    # ------------------------------------------------------------------
    # high-level convenience
    # ------------------------------------------------------------------
    def get_financial_data(self, ticker: str) -> Optional[Dict]:
        cik = self.get_company_cik(ticker)
        if not cik:
            return None

        facts = self.get_company_facts(cik)
        if not facts:
            print(f"Could not fetch facts for {ticker}")
            return None

        metrics = self.extract_financial_metrics(facts, ticker)
        metrics["ticker"] = ticker
        metrics["cik"] = cik
        metrics["entity_name"] = metrics.get("entity_name") or self.get_company_name(ticker)

        # Fetch SIC code and industry description from submissions endpoint
        submissions = self.get_company_submissions(cik)
        if submissions:
            metrics["sic_code"] = submissions.get("sic", "")
            metrics["sic_description"] = submissions.get("sicDescription", "")
            metrics["entity_name"] = submissions.get("name", "") or metrics["entity_name"]
        else:
            metrics["sic_description"] = ""

        return metrics

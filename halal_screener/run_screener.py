"""
Standalone Shariah compliance screener using the same 3-state pipeline
as the trading bot: compliant / non_compliant / review_required.

Usage:
    python -m halal_screener.run_screener AAPL MSFT GOOGL
"""

import sys
from typing import Dict, List

# The screener lives inside halal_screener/ but reuses the project-level
# HalalData which already wires up SECLoader → BusinessRules → RatioRules.
sys.path.insert(0, ".")
from halal_data import HalalData, COMPLIANT, NON_COMPLIANT, REVIEW_REQUIRED


class HalalScreener:
    """Complete Shariah compliance screener (3-state)."""

    def __init__(self) -> None:
        self.halal = HalalData()

    def screen_stock(self, ticker: str) -> Dict:
        """Screen a single ticker.  Returns ``(status, details)``."""
        status, details = self.halal.classify(ticker)
        return {"ticker": ticker, "status": status, **details}

    def screen_multiple(self, tickers: List[str]) -> Dict[str, Dict]:
        results: Dict[str, Dict] = {}
        for ticker in tickers:
            try:
                results[ticker] = self.screen_stock(ticker)
            except Exception as e:
                print(f"Error screening {ticker}: {e}")
                results[ticker] = {"ticker": ticker, "status": REVIEW_REQUIRED, "error": str(e)}
        return results

    @staticmethod
    def generate_report(result: Dict) -> str:
        ticker = result["ticker"]
        status = result.get("status", "unknown")

        status_label = {
            COMPLIANT: "HALAL COMPLIANT",
            NON_COMPLIANT: "NOT COMPLIANT",
            REVIEW_REQUIRED: "REVIEW REQUIRED",
        }.get(status, status.upper())

        lines = [
            f"\n{'=' * 60}",
            f"Shariah Compliance Report: {ticker}",
            f"{'=' * 60}",
            f"Status: {status_label}",
        ]

        if "error" in result:
            lines.append(f"Error: {result['error']}")
            return "\n".join(lines)

        # Business check
        biz = result.get("business_check", {})
        lines.append("\nBusiness Activity Check:")
        lines.append(f"  Category: {biz.get('category', 'N/A')}")
        lines.append(f"  Compliant: {'Yes' if biz.get('is_compliant') else 'No'}")
        if biz.get("review_required"):
            lines.append("  * Requires manual review")
        for r in biz.get("reasons", []):
            lines.append(f"    - {r}")

        # Ratio check
        ratio = result.get("ratio_check", {})
        lines.append(f"\nFinancial Ratio Checks:")
        lines.append(f"  {ratio.get('summary', 'N/A')}")

        for name, chk in ratio.get("checks", {}).items():
            val = chk["value"]
            thr = chk["threshold"]
            if val is None:
                sym = "?"
                val_str = "N/A"
            else:
                sym = "+" if chk["passed"] else "x"
                val_str = f"{val:.2%}"
            lines.append(f"  [{sym}] {name:40} {val_str:>8}  (max {thr:.2%})")

        if ratio.get("core_unknowns"):
            lines.append(f"  Core unknowns (blocking): {', '.join(ratio['core_unknowns'])}")

        score = result.get("compliance_score")
        if score is not None:
            lines.append(f"\nCompliance Score: {score:.2%}")

        lines.append(f"{'=' * 60}")
        return "\n".join(lines)


def main() -> None:
    print("=" * 60)
    print("Halal Stock Screener — Shariah Compliance Checker")
    print("=" * 60)

    screener = HalalScreener()

    if len(sys.argv) > 1:
        tickers = [t.upper() for t in sys.argv[1:]]
    else:
        tickers = ["AAPL", "MSFT", "GOOGL"]
        print(f"\nNo tickers provided. Using defaults: {', '.join(tickers)}")
        print("Usage: python -m halal_screener.run_screener TICKER1 TICKER2 ...\n")

    results = screener.screen_multiple(tickers)

    compliant = []
    non_compliant = []
    review = []

    for ticker, result in results.items():
        print(screener.generate_report(result))
        s = result.get("status")
        if s == COMPLIANT:
            compliant.append(ticker)
        elif s == NON_COMPLIANT:
            non_compliant.append(ticker)
        else:
            review.append(ticker)

    print(f"\n{'=' * 60}")
    print("SUMMARY")
    print(f"{'=' * 60}")
    print(f"Total screened:   {len(results)}")
    print(f"Compliant:        {len(compliant):>3}  {', '.join(compliant) or 'None'}")
    print(f"Non-compliant:    {len(non_compliant):>3}  {', '.join(non_compliant) or 'None'}")
    print(f"Review required:  {len(review):>3}  {', '.join(review) or 'None'}")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()


if __name__ == "__main__":
    main()

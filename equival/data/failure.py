"""Chance that a company fails within ten years, by bond rating: Damodaran's table.

From the "Failure Rate worksheet" of his valuation spreadsheet (fcffsimpleginzu.xlsx, January 2026), approach 1,
"Using a corporate bond rating": cumulative default probabilities over a ten-year horizon ("if you use the 10-year
likelihood of failure, the chance of failure for a BB rated firm is 11.78%").
"""

TEN_YEAR_DEFAULT: dict[str, float] = {
    "AAA": 0.0070,
    "AA": 0.0072,
    "A": 0.0124,
    "BBB": 0.0332,
    "BB": 0.1178,
    "B": 0.2374,
    "CCC/C": 0.5038,
}


def rating_class(rating: str) -> str:
    """A synthetic rating (AA, BB+, B-, D...) in the table's classes; anything below B is CCC/C."""
    r = rating.split(" ", 1)[0].rstrip("+-")
    return r if r in TEN_YEAR_DEFAULT else "CCC/C"

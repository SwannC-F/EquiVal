"""Every number EquiVal uses says where it came from.

A valuation is only as good as its weakest assumption, and the weakest one is usually the one
nobody remembers choosing. `Sourced` carries a value together with its origin so that the API,
the web app and the Excel export can all show it next to the figure.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Source(StrEnum):
    REPORTED = "reported"  # read from the company's filed statements
    MARKET = "market"  # a market quote: price, beta, bond yield
    DERIVED = "derived"  # computed from reported or market figures
    REFERENCE = "reference"  # a published dataset (Damodaran), dated
    DEFAULT = "default"  # a modelling convention, no data behind it
    USER = "user"  # typed by the person running the valuation


@dataclass(frozen=True, slots=True)
class Sourced:
    value: float
    source: Source
    note: str = ""

    def override(self, value: float, note: str = "") -> Sourced:
        return Sourced(value, Source.USER, note or f"was {self.value:.4g} ({self.source})")

    def to_dict(self) -> dict[str, object]:
        return {"value": self.value, "source": str(self.source), "note": self.note}

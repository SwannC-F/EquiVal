"""A private company, described by whoever values it: the one input the market cannot give.

A listed company comes from Yahoo Finance. A private one comes from this sheet, filled in by hand,
from an Excel template or by an AI agent reading the accounts. It turns into the same snapshot the
engine values, with every figure tagged as entered by the user.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from equival.core.provenance import Source, Sourced
from equival.data.yahoo import Snapshot


class PastYear(BaseModel):
    """One reported fiscal year. Revenue is enough; the rest sharpens the track record."""

    year: str = Field(description="Fiscal year end, e.g. 2025 or 2025-12-31")
    revenue: float = Field(gt=0)
    operating_income: float | None = None
    pretax_income: float | None = None
    tax_provision: float | None = None
    debt: float | None = Field(default=None, ge=0)
    leases: float | None = Field(default=None, ge=0)
    cash: float | None = Field(default=None, ge=0)
    book_equity: float | None = None


class PlanYear(BaseModel):
    """One year of the management's business plan."""

    year: str = Field(description="Fiscal year end, e.g. 2026")
    revenue: float = Field(gt=0)
    operating_income: float | None = Field(default=None, description="Operating income (EBIT) in the plan")


class PrivateCompany(BaseModel):
    """The company sheet. Amounts are in `currency`, in units (not thousands or millions)."""

    name: str = Field(min_length=1)
    country: str = Field(description="Country of domicile, in English, e.g. France")
    industry: str = Field(description="One of Damodaran's industry groups, as /api/reference lists them")
    currency: str = Field(min_length=3, max_length=3, description="ISO code of the statements, e.g. EUR")
    as_of: str = Field(default_factory=lambda: date.today().isoformat(), description="Date of the last figures")

    # Last fiscal year, or the last twelve months.
    revenue: float = Field(gt=0)
    operating_income: float
    depreciation: float | None = Field(default=None, ge=0, description="Depreciation and amortisation")
    capex: float | None = Field(default=None, ge=0, description="Capital expenditure, as a positive number")
    interest_expense: float | None = Field(default=None, ge=0)
    pretax_income: float | None = None
    tax_provision: float | None = None
    non_recurring: float | None = Field(
        default=None,
        description="One-off charges included in operating income (restructuring, a non-market owner's pay...), "
        "positive to add them back; negative for one-off gains",
    )

    # Balance sheet at the same date.
    debt: float = Field(ge=0, description="Financial debt, lease liabilities included")
    cash: float = Field(ge=0)
    leases: float | None = Field(default=None, ge=0, description="Lease liabilities, the part of debt that is rent")
    book_equity: float | None = None
    minority_interest: float | None = Field(default=None, ge=0)
    non_operating_assets: float | None = Field(default=None, ge=0)
    other_debt_like: float | None = Field(
        default=None, ge=0, description="Unfunded pensions, earn-outs due, shareholder loans, factoring: owed like debt"
    )
    tax_losses: float | None = Field(default=None, ge=0, description="Tax losses carried forward")
    receivables: float | None = Field(default=None, ge=0, description="Trade receivables")
    inventory: float | None = Field(default=None, ge=0)
    payables: float | None = Field(default=None, ge=0, description="Trade payables")

    plan: list[PlanYear] = Field(default_factory=list, max_length=10, description="The management's business plan")
    history: list[PastYear] = Field(default_factory=list, description="Earlier fiscal years, any order")

    # What a seller asks for the whole business, debt included. Optional.
    asking_enterprise_value: float | None = Field(default=None, gt=0)

    @field_validator("currency")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()

    @model_validator(mode="after")
    def _leases_within_debt(self) -> PrivateCompany:
        if self.leases is not None and self.leases > self.debt:
            raise ValueError("Leases are part of debt: debt must include them, so it cannot be smaller.")
        return self

    def total_debt(self) -> float:
        """Financial debt and the other claims owed like it, as Damodaran counts them."""
        return self.debt + (self.other_debt_like or 0.0)

    def asking_equity_value(self) -> float | None:
        """What the asking price leaves for the shareholders, once debt and the rest are settled."""
        if self.asking_enterprise_value is None:
            return None
        return (
            self.asking_enterprise_value
            - self.total_debt()
            + self.cash
            - (self.minority_interest or 0.0)
            + (self.non_operating_assets or 0.0)
        )

    def to_snapshot(self) -> Snapshot:
        def entered(value: float, note: str = "entered in the company sheet") -> Sourced:
            return Sourced(float(value), Source.USER, note)

        ebit = self.operating_income + (self.non_recurring or 0.0)
        fields: dict[str, Sourced] = {
            "revenue": entered(self.revenue),
            "operating_income": entered(ebit)
            if not self.non_recurring
            else Sourced(
                ebit,
                Source.USER,
                f"adjusted: {self.operating_income:,.0f} reported, {self.non_recurring:+,.0f} of one-off items "
                "reversed",
            ),
            "debt": entered(self.total_debt())
            if not self.other_debt_like
            else Sourced(
                self.total_debt(),
                Source.USER,
                f"{self.debt:,.0f} of financial debt and leases + {self.other_debt_like:,.0f} owed like debt "
                "(pensions, earn-outs, shareholder loans)",
            ),
            "cash": entered(self.cash),
            # Values are for the whole equity: one "share" is the company.
            "shares": Sourced(1.0, Source.DEFAULT, "private company: values are for the whole equity"),
        }
        optional = {
            "interest_expense": self.interest_expense,
            "pretax_income": self.pretax_income,
            "tax_provision": self.tax_provision,
            "leases": self.leases,
            "book_equity": self.book_equity,
            "minority_interest": self.minority_interest,
            "non_operating_assets": self.non_operating_assets,
            "nol": self.tax_losses,
            "receivables": self.receivables,
            "inventory": self.inventory,
            "payables": self.payables,
        }
        fields.update({k: entered(v) for k, v in optional.items() if v is not None})
        if self.depreciation is not None:
            fields["da"] = entered(self.depreciation)
            fields["ebitda"] = Sourced(ebit + self.depreciation, Source.DERIVED, "operating income + depreciation")
        if self.capex is not None:
            fields["capex"] = entered(-self.capex)  # the engine reads capex as a cash outflow
        equity_price = self.asking_equity_value()
        if equity_price is not None:
            if equity_price <= 0:
                raise ValueError("The asking price does not cover the debt: the equity it implies is not positive.")
            fields["price"] = Sourced(
                equity_price,
                Source.USER,
                f"asking enterprise value {self.asking_enterprise_value:,.0f} less net debt and minorities",
            )

        history: list[dict[str, Any]] = [
            {k: v for k, v in y.model_dump().items() if v is not None} for y in self.history
        ]
        history.append(
            {
                k: v
                for k, v in {
                    "year": self.as_of,
                    "revenue": self.revenue,
                    "operating_income": self.operating_income,
                    "pretax_income": self.pretax_income,
                    "tax_provision": self.tax_provision,
                    "debt": self.debt,
                    "leases": self.leases,
                    "cash": self.cash,
                    "book_equity": self.book_equity,
                }.items()
                if v is not None
            }
        )
        history.sort(key=lambda h: str(h["year"]))
        return Snapshot(
            ticker="",
            name=self.name,
            currency=self.currency,
            financial_currency=self.currency,
            country=self.country,
            sector="",
            industry=self.industry,
            summary="",
            as_of=self.as_of,
            fields=fields,
            history=history,
            plan=sorted(
                ({k: v for k, v in p.model_dump().items() if v is not None} for p in self.plan),
                key=lambda p: str(p["year"]),
            ),
            private=True,
        )

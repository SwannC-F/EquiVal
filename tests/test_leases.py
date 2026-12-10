"""Leases: counted once, whether the company reports under US GAAP or IFRS 16."""

from collections.abc import Callable
from dataclasses import replace

import pytest

from equival.build import build
from equival.core.history import track_record
from equival.core.provenance import Source, Sourced
from equival.data.yahoo import Snapshot
from equival.report.excel import workbook


@pytest.fixture
def leasing(snap: Snapshot) -> Snapshot:
    """The test company with 1,000 of its 3,000 debt being lease liabilities."""
    fields = {**snap.fields, "leases": Sourced(1_000.0, Source.REPORTED, "fixture")}
    history = [{**h, "operating_income": 1_200.0, "leases": 1_000.0} for h in snap.history]
    return replace(snap, fields=fields, history=history)


def test_us_gaap_adds_lease_interest_back(leasing: Snapshot) -> None:
    case = build(leasing)
    kd = case.assumptions["pre_tax_cost_of_debt"].value
    assert case.assumptions["lease_adjustment"].value == 1
    assert case.assumptions["lease_interest"].value == pytest.approx(1_000.0 * kd)
    assert case.drivers.operating_income == pytest.approx(1_500.0 + 1_000.0 * kd)
    # The interest cover a lender sees counts the lease interest on both sides.
    cover = (1_500.0 + 1_000.0 * kd) / (150.0 + 1_000.0 * kd)
    assert case.cost_of_capital.interest_coverage == pytest.approx(cover, rel=0.05)


def test_adjustment_raises_value_and_can_be_switched_off(leasing: Snapshot) -> None:
    on, off = build(leasing), build(leasing, {"lease_adjustment": 0})
    assert off.drivers.operating_income == pytest.approx(1_500.0)
    assert off.assumptions["lease_adjustment"].source == Source.USER
    assert on.valuation().value_per_share > off.valuation().value_per_share


def test_ifrs_filers_are_left_alone(leasing: Snapshot) -> None:
    case = build(replace(leasing, country="France", currency="EUR", financial_currency="EUR"))
    assert case.assumptions["lease_adjustment"].value == 0
    assert "IFRS 16" in case.assumptions["lease_adjustment"].note
    assert case.drivers.operating_income == pytest.approx(1_500.0)


def test_no_leases_no_adjustment(snap: Snapshot) -> None:
    case = build(snap)
    assert case.assumptions["lease_interest"].value == 0
    assert case.drivers.operating_income == pytest.approx(1_500.0)


@pytest.mark.parametrize("overrides", [{}, {"lease_adjustment": 0}, {"pre_tax_cost_of_debt": 0.08, "leases": 2_000.0}])
def test_excel_follows_the_adjustment(
    leasing: Snapshot, overrides: dict[str, float], recalculate: Callable[[bytes], float]
) -> None:
    case = build(leasing, overrides)
    assert recalculate(workbook(case)) == pytest.approx(case.valuation().value_per_share, rel=1e-9)


def test_track_record_gets_the_same_treatment(leasing: Snapshot) -> None:
    plain = track_record(leasing.history)["rows"][-1]
    adjusted = track_record(leasing.history, lease_rate=0.05)["rows"][-1]
    assert plain["margin"] == pytest.approx(1_200.0 / 10_000.0)
    assert adjusted["margin"] == pytest.approx((1_200.0 + 50.0) / 10_000.0)

"""One end-to-end run on real data. Deselect with -m 'not network'."""

import pytest

pytestmark = pytest.mark.network


@pytest.fixture(autouse=True)
def offline() -> None:  # overrides the conftest fixture: this test is meant to go online
    return None


def test_real_company_end_to_end() -> None:
    from equival.build import build
    from equival.data.yahoo import snapshot

    case = build(snapshot("MSFT"))
    v = case.valuation()
    assert v.value_per_share > 0
    assert case.assumptions["risk_free"].source == "market"

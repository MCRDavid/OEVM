"""Tesla's congestion fees, read only under the owner's congestion_fees decision.

Tesla's tariffs add a price component, CONGESTION_TIME, and two restrictions,
min_vehicle_soc and min_congestion_threshold, that OCPI 2.2.1 does not define. On
1 December 2026 the owner decided to show the fee as an extra. Every value here is made up.
"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from adapters.ocpi_221.normalise import IssueLog, tariff_from_ocpi
from pipeline import pricing
from pipeline.registry import load_registry

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
SOURCE = "https://tesla.example/ocpi/cpo/2.2.1/tariffs"
TESLA = load_registry()["tesla"]


def raw_tariff(**restrictions) -> dict:
    return {
        "country_code": "US",
        "party_id": "TSL",
        "id": "MADE-UP-DC",
        "currency": "GBP",
        "elements": [
            {"price_components": [{"type": "ENERGY", "price": 0.55, "vat": 20.0, "step_size": 1}]},
            {
                "price_components": [
                    {"type": "CONGESTION_TIME", "price": 30.0, "vat": 20.0, "step_size": 1}
                ],
                "restrictions": restrictions
                or {"min_vehicle_soc": 80, "min_congestion_threshold": 90},
            },
        ],
        "last_updated": "2026-12-01T09:00:00Z",
    }


def read(raw: dict, config=TESLA):
    issues = IssueLog()
    tariff = tariff_from_ocpi(raw, config, source_url=SOURCE, fetched_at=NOW, issues=issues)
    return tariff, issues


def test_the_fee_is_shown_as_an_extra_with_its_conditions():
    tariff, _issues = read(raw_tariff())
    fee = tariff.elements[1]
    assert fee.price_components[0].type == "congestion_time"
    assert fee.restrictions.min_vehicle_soc == 80
    assert fee.restrictions.min_congestion_threshold == 90
    shown = pricing.describe_tariff(tariff)
    assert shown.state == "priced"
    # £30 an hour plus 20% VAT is £36 an hour, 60p a minute.
    assert shown.text.startswith("66p per kWh, plus 60p per minute congestion fee")
    assert "when the battery is at 80% or more and the site is at least 90% busy" in shown.text


def test_the_fee_never_changes_the_price_per_kwh_on_the_map():
    tariff, _issues = read(raw_tariff())
    low, high, vat = pricing.energy_range(tariff)
    assert low == high == Decimal("0.66") and vat
    assert pricing.week_prices(tariff) is not None


def test_each_extension_is_logged_as_an_issue():
    _tariff, issues = read(raw_tariff())
    text = " ".join(issues.lines())
    assert "CONGESTION_TIME" in text
    assert "min_vehicle_soc" in text
    assert "min_congestion_threshold" in text


def test_without_the_owners_decision_the_tariff_is_refused_as_any_unknown_type_is():
    # The adapter skips a tariff whose component type is not OCPI 2.2.1 (KeyError).
    other = TESLA.model_copy(update={"congestion_fees": None})
    with pytest.raises(KeyError, match="CONGESTION_TIME"):
        read(raw_tariff(), config=other)


def test_small_and_large_fees_per_minute():
    assert pricing.per_minute(Decimal("36")) == "60p"
    assert pricing.per_minute(Decimal("90")) == "£1.50"

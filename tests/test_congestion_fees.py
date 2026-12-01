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


# Tesla's tariff shape, as its feed sent it on 1 December 2026 (prices made up).

EVERY_DAY = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]


def tesla_shaped() -> dict:
    def band(price, start, end):
        return {
            "price_components": [{"type": "ENERGY", "price": price, "step_size": 1}],
            "restrictions": {"start_time": start, "end_time": end, "day_of_week": EVERY_DAY},
        }

    busy = {"min_vehicle_soc": 80, "min_congestion_threshold": 90}
    raw = raw_tariff()
    raw["elements"] = [
        {
            "price_components": [{"type": "CONGESTION_TIME", "price": 0.0, "step_size": 60}],
            "restrictions": {**busy, "min_duration": 0, "max_duration": 300},
        },
        {
            "price_components": [{"type": "CONGESTION_TIME", "price": 30.0, "step_size": 60}],
            "restrictions": dict(busy),
        },
        band(0.25, "00:00", "04:00"),
        band(0.25, "04:00", "08:00"),
        band(0.65, "08:00", "18:00"),
        band(0.37, "18:00", "22:00"),
        band(0.25, "22:00", "00:00"),
        {"price_components": [{"type": "ENERGY", "price": 0.58, "step_size": 1}]},
    ]
    return raw


def test_tesla_prices_are_laid_out_like_opening_hours():
    tariff, _issues = read(tesla_shaped())
    assert pricing.describe_tariff(tariff, added_vat=20).text == (
        "Every day:\n"
        "midnight to 08:00: 30p per kWh\n"
        "08:00 to 18:00: 78p per kWh\n"
        "18:00 to 22:00: 44p per kWh\n"
        "22:00 to midnight: 30p per kWh\n"
        "Plus 60p per minute congestion fee after the first 5 minutes when the battery is "
        "at 80% or more and the site is at least 90% busy\n"
        "Prices including VAT*"
    )


def test_the_price_with_no_conditions_that_never_applies_is_left_out():
    tariff, _issues = read(tesla_shaped())
    text = pricing.describe_tariff(tariff).text
    assert "58p" not in text and "otherwise" not in text
    # So the map can give the price for now rather than "from" the lowest.
    week, _vat = pricing.week_prices(tariff)
    assert [price for _, price in week[:4]] == [
        Decimal("0.25"),
        Decimal("0.65"),
        Decimal("0.37"),
        Decimal("0.25"),
    ]


def test_a_price_with_no_conditions_still_applies_where_the_times_leave_a_gap():
    raw = tesla_shaped()
    raw["elements"][6]["restrictions"]["start_time"] = "23:00"  # 22:00 to 23:00 uncovered
    tariff, _issues = read(raw)
    assert "58p" in pricing.describe_tariff(tariff).text


def test_an_unknown_restriction_is_logged_with_the_kinds_of_price_it_was_on():
    raw = tesla_shaped()
    raw["elements"][2]["restrictions"]["max_congestion"] = 50
    raw["elements"][1]["restrictions"]["min_congestion"] = 90
    _tariff, issues = read(raw)
    lines = issues.lines()
    assert (
        "tariff restriction 'max_congestion' is not an OCPI 2.2.1 field; ignored (on ENERGY prices)"
        in lines
    )
    assert (
        "tariff restriction 'min_congestion' is not an OCPI 2.2.1 field; ignored "
        "(on CONGESTION_TIME prices)" in lines
    )

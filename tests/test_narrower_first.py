"""Tariffs whose parts overlap and come in a changing order (ADR 0043, no network)."""

from datetime import UTC, date, datetime
from functools import cache
from itertools import permutations
from pathlib import Path

import pytest

from adapters.ocpi_221.normalise import IssueLog, tariff_from_ocpi
from adapters.replay import ReplayTransport
from pipeline import run, transparency
from pipeline.pricing import describe_tariff, energy_range, week_prices
from pipeline.registry import load_registry
from pipeline.tariffs import lowest_energy
from schema.models import Tariff, TariffElement
from schema.operator import NarrowerElementsFirst, OperatorConfig
from schema.overlaps import Reach, decided_by_width, narrower_first, overlapping, without_repeats

FIXTURES = Path(__file__).parent / "fixtures"
URL = "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/tariffs/"
WHEN = datetime(2026, 12, 27, 4, 18, tzinfo=UTC)
DECISION = NarrowerElementsFirst(decided=date(2026, 12, 28), basis="Test.", evidence_url=URL)
ALL_DAY = {"start_time": "00:00", "end_time": "23:59"}


@cache
def config(decided: bool = True) -> OperatorConfig:
    return load_registry()["shell_recharge"].model_copy(
        update={"narrower_elements_first": DECISION if decided else None}
    )


def part(when: dict | None = None, vat: float | None = 20, **prices: float) -> dict:
    kinds = {"kwh": "ENERGY", "time": "TIME", "parked": "PARKING_TIME", "flat": "FLAT"}
    element = {
        "price_components": [
            {"type": kinds[kind], "price": price, "vat": vat, "step_size": 1}
            for kind, price in prices.items()
        ]
    }
    return element | ({"restrictions": when} if when else {})


def read(parts: list[dict], decided: bool = True) -> tuple[Tariff, IssueLog]:
    issues = IssueLog()
    raw = {"id": "T1", "currency": "GBP", "country_code": "GB", "party_id": "TNM"}
    raw |= {"elements": parts, "last_updated": "2026-12-11T09:44:42Z"}
    tariff = tariff_from_ocpi(raw, config(decided), source_url=URL, fetched_at=WHEN, issues=issues)
    return tariff, issues


def elements(parts: list[dict]) -> list[TariffElement]:
    return read(parts)[0].elements


# Shapes seen in the daily fetches of 19 to 27 December 2026.
NIGHT_AND_DAY = [
    part(ALL_DAY, kwh=0.325),
    part({"start_time": "07:00", "end_time": "23:59"}, kwh=0.4583),
]
THREE_PRICES = [
    part({"start_time": "00:00", "end_time": "06:59"}, kwh=0.375),
    part({"start_time": "07:00", "end_time": "23:59"}, kwh=0.4667),
    part({"start_time": "16:00", "end_time": "19:59"}, kwh=0.5583),
    part({"start_time": "20:00", "end_time": "23:59", "day_of_week": ["MONDAY"]}, kwh=0.4667),
]
PARKING_FEE = [
    part(ALL_DAY, kwh=0.55),
    part(time=0, parked=0),
    part(ALL_DAY | {"min_duration": 7200}, time=8.33, parked=8.33),
]
FEE_THAT_STOPS = [
    part(parked=0),
    part({"min_duration": 2700}, parked=10.8),
    part({"min_duration": 20700}, parked=0),
    part(kwh=0.7),
]
NIGHT_TARIFF = [
    part(ALL_DAY, kwh=0.41),
    part(ALL_DAY | {"min_duration": 36000}, kwh=0.41, time=45),
    part({"start_time": "07:00", "end_time": "20:59"}, kwh=0.68),
    part({"start_time": "07:00", "end_time": "20:59", "min_duration": 36000}, kwh=0.68, time=45),
]


@pytest.mark.parametrize(
    ("parts", "text"),
    [
        (
            NIGHT_AND_DAY,
            "Every day:\nmidnight to 07:00: 39p per kWh\n07:00 to 23:59: 55p per kWh\n"
            "Prices including VAT",
        ),
        (
            THREE_PRICES,
            "Every day:\nmidnight to 06:59: 45p per kWh\n07:00 to 16:00: 56p per kWh\n"
            "16:00 to 19:59: 67p per kWh\n19:59 to 23:59: 56p per kWh\nPrices including VAT",
        ),
        (
            PARKING_FEE,
            "66p per kWh, plus £10.00 per hour charging after 2 hours, plus £10.00 per hour "
            "parked after 2 hours including VAT",
        ),
        (
            FEE_THAT_STOPS,
            "84p per kWh, plus £12.96 per hour parked after 45 minutes until 345 minutes "
            "including VAT",
        ),
        (
            NIGHT_TARIFF,
            "Every day:\nmidnight to 07:00: 49p per kWh\n07:00 to 20:59: 82p per kWh\n"
            "20:59 to midnight: 49p per kWh\nPlus £54.00 per hour charging after 10 hours\n"
            "Prices including VAT",
        ),
    ],
)
def test_the_price_is_the_same_whatever_order_the_parts_come_in(parts, text):
    for order in permutations(parts):
        tariff, _ = read(list(order))
        assert tariff.narrower_first
        assert describe_tariff(tariff).text == text
        # The tariff itself is kept as the feed sent it.
        assert [e.price_components[0].price for e in tariff.elements] == [
            e["price_components"][0]["price"] for e in order
        ]


def test_without_the_decision_the_first_part_that_applies_is_used():
    """OCPI 2.2.1's own reading, which hides the day price when the all-day one is first."""
    wide_first, _ = read(NIGHT_AND_DAY, decided=False)
    assert not wide_first.narrower_first
    assert describe_tariff(wide_first).text == "39p per kWh including VAT"
    assert "55p" in describe_tariff(read(NIGHT_AND_DAY[::-1], decided=False)[0]).text
    assert "parked" not in describe_tariff(read(PARKING_FEE, decided=False)[0]).text


def test_the_lowest_and_highest_price_and_the_price_by_time_follow_the_narrower_part():
    tariff, issues = read(NIGHT_AND_DAY)
    low, high, vat = energy_range(tariff)
    assert (str(low), str(high), vat) == ("0.39", "0.55", True)
    assert lowest_energy([tariff])[2], "the label says from: the price is dearer by day"
    assert [str(price) for _, price in week_prices(tariff)[0]][:3] == ["0.39", "0.55", "0.39"]
    # With the 16:00 price listed last there was no price by time of day at all.
    assert week_prices(read(THREE_PRICES, decided=False)[0]) is None
    assert week_prices(read(THREE_PRICES)[0]) is not None
    assert any("fewer cases is used first" in line for line in issues.lines())


def test_a_stray_minute_gets_a_line_only_when_its_price_is_on_no_other():
    # 39p is on the line for the night, so 23:59 to midnight needs none. Its price stays.
    tariff, _ = read(NIGHT_AND_DAY)
    assert "23:59 to midnight" not in describe_tariff(tariff).text
    assert week_prices(tariff)[0][2][0] == 23 * 60 + 59
    # Here 44p applies only for a minute at 06:59 and at 23:59, and it is the lowest price.
    tariff, _ = read([part(ALL_DAY, kwh=0.3667), *THREE_PRICES])
    text = describe_tariff(tariff).text
    assert "06:59 to 07:00: 44p per kWh" in text and "23:59 to midnight: 44p per kWh" in text
    assert str(energy_range(tariff)[0]) == "0.44"


def test_a_tariff_whose_parts_never_overlap_is_read_as_before():
    parts = [
        part({"start_time": "00:00", "end_time": "07:00"}, kwh=0.4),
        part({"start_time": "07:00", "end_time": "00:00"}, kwh=0.6),
        part(flat=1),
    ]
    tariff, issues = read(parts)
    assert not tariff.narrower_first and not issues.lines()
    # Nor is one whose overlapping parts have no conditions: that is ADR 0036's case.
    assert not read([part(kwh=0.4), part(kwh=0.6)])[0].narrower_first


def test_an_overlap_that_width_does_not_decide_is_read_in_the_order_sent():
    morning = part({"start_time": "06:00", "end_time": "12:00"}, kwh=0.4)
    midday = part({"start_time": "10:00", "end_time": "14:00"}, kwh=0.6)
    tariff, issues = read([morning, midday])
    assert not tariff.narrower_first
    assert any("neither inside the other" in line for line in issues.lines())
    # A part for just what the two share decides it.
    shared = part({"start_time": "10:00", "end_time": "12:00"}, kwh=0.5)
    assert read([morning, midday, shared])[0].narrower_first
    # The same times at different prices cannot be told apart.
    again = part({"start_time": "06:00", "end_time": "12:00"}, kwh=0.5)
    assert not decided_by_width(elements([morning, again]))
    # A price that is the same in both leaves nothing to decide.
    assert decided_by_width(elements([morning, part({"start_time": "10:00"}, kwh=0.4)]))


def test_reservation_prices_do_not_count_as_an_overlap():
    held = part({"reservation": "RESERVATION"}, time=1)
    assert not read([part(time=2), held])[0].narrower_first


def test_width_reads_days_times_past_midnight_and_limits():
    def reach(**when) -> Reach:
        return Reach.of(elements([part(when, kwh=1)])[0])

    everything = Reach.of(elements([part(kwh=1)])[0])
    night = reach(start_time="22:00", end_time="06:00")
    assert night.week.bit_count() == 8 * 60 * 7
    assert reach(start_time="00:00", end_time="23:59") == everything
    assert everything.covers(night) and not night.covers(everything)
    assert night.covers(reach(start_time="23:00", end_time="00:00", day_of_week=["FRIDAY"]))
    assert night.shared(reach(start_time="06:00", end_time="22:00")) is None
    assert reach(max_kwh=10).shared(reach(min_kwh=10)) is None
    assert reach(min_power=50).covers(reach(min_power=100, max_power=200))
    assert reach(start_date="2026-01-01").covers(reach(start_date="2026-06-01"))
    assert reach(end_date="2026-06-01").shared(reach(start_date="2026-06-01")) is None


def test_prices_that_change_nothing_are_left_out():
    ordered = narrower_first(elements(THREE_PRICES))
    kept = without_repeats(ordered)
    assert len(ordered) == 4 and len(kept) == 3
    assert all(e.restrictions.day_of_week == [] for e in kept)
    # Kept when a price between them differs, because then it does change something.
    layers = [
        part({"start_time": "17:00", "end_time": "18:00"}, kwh=0.4),
        part({"start_time": "16:00", "end_time": "20:00"}, kwh=0.6),
        part(ALL_DAY, kwh=0.4),
    ]
    assert len(without_repeats(narrower_first(elements(layers)))) == 3
    assert overlapping(elements(layers))


def test_only_a_tariff_with_conditions_can_be_marked():
    data = read([part(kwh=0.4), part(kwh=0.6)])[0].model_dump()
    with pytest.raises(ValueError, match="needs an element with conditions"):
        Tariff.model_validate({**data, "narrower_first": True})


def test_the_transparency_page_shows_the_decision():
    page = transparency.render_html(transparency.build({"shell_recharge": config()}))
    assert "the one that applies in fewer cases is used" in page
    plain = transparency.render_html(transparency.build({"shell_recharge": config(False)}))
    assert "the one that applies in fewer cases is used" not in plain


def test_only_the_networks_the_owner_decided_on_carry_the_decision():
    """Never add one without the owner's decision (ADR 0043)."""
    decided = {
        i: str(c.narrower_elements_first.decided)
        for i, c in load_registry().items()
        if c.narrower_elements_first
    }
    networks = "allego chargepoint esb_ecars esb_energy ezo pod raw_charging shell_recharge"
    assert decided == dict.fromkeys(networks.split(), "2026-12-28")


@pytest.mark.parametrize(
    ("network", "text"),
    [
        ("allego", "after 45 minutes until 345 minutes"),
        ("esb_ecars", "per hour charging after 10 hours"),
        ("chargepoint", "plus £4.17 per hour parked after 4 hours"),
    ],
)
def test_recorded_tariffs_show_the_fee_after_a_set_time(network, text):
    result = run.run_operator(
        load_registry()[network],
        transport=ReplayTransport(FIXTURES / network),
        sleep=lambda _s: None,
        key=run.FIXTURE_KEY,
    )
    assert any(t.narrower_first and text in describe_tariff(t).text for t in result.tariffs)


# Repeats in tariffs with no decision on their order (ADR 0003, amended 29 December 2026).
DAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")


def shown(parts: list[dict]) -> str:
    return describe_tariff(read(parts, decided=False)[0]).text


def test_one_price_given_day_by_day_is_said_once():
    # Mer UK's shape: seven elements, one for each day, at one price.
    whole = [
        part(ALL_DAY | {"max_duration": 86400, "day_of_week": [day]}, kwh=0.475) for day in DAYS
    ]
    assert shown(whole) == "57p per kWh for the first 24 hours including VAT"
    # Five days at one price are weekdays; another price at weekends stays apart.
    weekend = [part({"max_duration": 86400, "day_of_week": [day]}, kwh=0.5) for day in DAYS[5:]]
    assert shown(whole[:5] + weekend) == (
        "57p per kWh on weekdays for the first 24 hours, "
        "60p per kWh at weekends for the first 24 hours including VAT"
    )


def test_a_price_repeated_under_a_condition_is_said_once():
    # ESB Energy's shapes: the same price again on Monday late in the session, and a fee.
    day = {"start_time": "07:00", "end_time": "21:00"}
    monday = {"start_time": "21:00", "end_time": "23:59", "day_of_week": ["MONDAY"]}
    night_and_day = [
        part(day, kwh=0.68),
        part(day | {"min_duration": 36000}, time=45, kwh=0.68),
        part(monday | {"min_duration": 38797}, kwh=0.41),
        part(ALL_DAY, kwh=0.41),
        part(ALL_DAY | {"min_duration": 36000}, time=45, kwh=0.41),
    ]
    text = shown(night_and_day)
    assert text.startswith(
        "Every day:\nmidnight to 07:00: 49p per kWh\n07:00 to 21:00: 82p per kWh"
    )
    assert text.count("per hour charging") == 1 and "seconds" not in text
    # So the map can show the price for now.
    assert week_prices(read(night_and_day, decided=False)[0]) is not None


def test_equal_prices_never_leave_each_other_out():
    twice = [part(kwh=0.5, flat=1), part(ALL_DAY, kwh=0.5, flat=1)]
    assert len(without_repeats(elements(twice))) == 1
    assert shown(twice) == "60p per kWh, plus £1.20 per session including VAT"


def test_a_repeat_is_kept_where_another_price_comes_between():
    # The evening price is first to apply, then the day's; the last one is not a repeat of
    # the first, because the day's price stands between them.
    parts = [
        part({"min_duration": 3600, "start_time": "17:00", "end_time": "18:00"}, kwh=0.5),
        part({"start_time": "16:00", "end_time": "20:00"}, kwh=0.4),
        part(kwh=0.5),
    ]
    assert shown(parts) == (
        "60p per kWh from 17:00 to 18:00 after 1 hour, 48p per kWh from 16:00 to 20:00, "
        "otherwise 60p per kWh including VAT"
    )

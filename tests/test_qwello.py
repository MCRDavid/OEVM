"""Qwello's public data, its own JSON read by adapters/qwello.py (no network)."""

import datetime as dt
import json
from collections import Counter
from pathlib import Path

import pytest

from adapters import qwello
from adapters.http import PoliteClient
from adapters.ocpi_221.normalise import IssueLog
from adapters.replay import ReplayTransport
from pipeline import run
from pipeline.geography import place_in_uk
from pipeline.pricing import VAT_UNSTATED_IN_PRICE, describe_tariff
from pipeline.registry import load_registry
from schema.operator import NonstandardStatuses, OperatorConfig

FIXTURES = Path(__file__).parent / "fixtures" / "qwello"
PREFIX = "qwello:GB:QWC:"
DATASET = (
    "https://api.qwello.eu/springspinne/v1/locations_groups"
    "?format=PUBLIC_DATA_FORMAT_FULL&country=gbr"
)
TARIFF_FILE = (
    "https://tariff-locations-file-production.s3.eu-central-1.amazonaws.com/tariff-view.json"
)
# Sites are found by postcode: their ids are uuids, which the key scan would flag.
REDFERN_CLOSE = "B92 8SJ"
LONDON_WALL = "EC2Y 5AS"
DECIDED = dt.date(2026, 12, 1)


def config(**update) -> OperatorConfig:
    return load_registry()["qwello"].model_copy(update=update)


def replay(cfg: OperatorConfig | None = None):
    sleeps: list[float] = []
    transport = ReplayTransport(FIXTURES)
    result = run.run_operator(cfg or config(), transport=transport, sleep=sleeps.append)
    return result, transport, sleeps


def recorded(name: str) -> object:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))["response"]["body"]


def raw_evses() -> list[dict]:
    return [
        evse
        for site in recorded("locations.json")["groupsFull"]
        for post in site["locations"]
        for evse in post["evses"]
    ]


def evses(result):
    return [e for loc in result.locations for e in loc.evses]


def connectors(result):
    return [c for e in evses(result) for c in e.connectors]


def test_the_operator_file_names_the_guides_addresses():
    cfg = load_registry()["qwello"]
    assert cfg.adapter == "custom" and "qwello" in run.CUSTOM_ADAPTERS
    assert cfg.endpoints["locations"].url == DATASET
    assert cfg.endpoints["tariffs"].url == TARIFF_FILE
    assert cfg.auth.method == "none" and cfg.auth.secret_name is None
    # 30 requests a minute for each IP address: 2 s each, plus the 1 s margin.
    (limit,) = cfg.rate_limit.limits
    assert (limit.requests, limit.per_seconds) == (30, 60)
    assert cfg.rate_limit.min_seconds_between_requests == 3


def test_the_dataset_and_the_tariff_file_are_read_in_one_request_each():
    result, transport, sleeps = replay()
    assert transport.requested == [DATASET, TARIFF_FILE]
    assert result.complete and result.requests == 2
    # The two addresses are on different hosts, so neither waits for the other.
    assert sleeps == []


def test_a_status_refresh_reads_the_dataset_alone():
    transport = ReplayTransport(FIXTURES)
    with PoliteClient(config(), transport=transport, sleep=lambda _s: None) as client:
        result = qwello.fetch(config(), client, statuses_only=True)
    assert transport.requested == [DATASET]
    assert result.statuses_only and "tariffs" not in result.modules
    assert len(result.locations) == 6
    assert all(c.tariff_ids == [] for c in connectors(result))


def test_each_site_becomes_one_location_holding_its_posts_evses():
    result, _, _ = replay()
    assert len(result.locations) == 6
    assert all(location.id.startswith(PREFIX) for location in result.locations)
    assert len(evses(result)) == len(raw_evses()) == 26
    (site,) = [loc for loc in result.locations if loc.address.postal_code == REDFERN_CLOSE]
    assert (site.address.street, site.address.city, site.address.postal_code) == (
        "37 Redfern Close",
        "Solihull",
        "B92 8SJ",
    )
    # Named as Qwello's tariff file names the site's EVSEs, as published.
    assert site.address.country == "GBR" and site.name == "Redfern Close 37"
    assert site.opening_hours.twenty_four_seven
    assert site.last_updated == dt.datetime(2026, 12, 1, 15, 6, 49, tzinfo=dt.UTC)
    (car_park,) = [loc for loc in result.locations if loc.address.postal_code == LONDON_WALL]
    # A name in the site's own address comes first.
    assert car_park.name == "London Wall Car Park"
    assert all(location.name for location in result.locations)
    assert len(car_park.evses) == 10
    # Each EVSE keeps Qwello's EVSE id and its own update time.
    evse_ids = {e.evse_id for e in evses(result)}
    assert evse_ids == {e["evseId"] for e in raw_evses()}
    assert all(e.status_at is not None for e in evses(result))


def test_every_location_is_genuinely_in_the_uk():
    result, _, _ = replay()
    for location in result.locations:
        point = location.coordinates
        assert place_in_uk(point.latitude, point.longitude, location.address.postal_code)


def test_sites_with_no_publish_flag_are_kept_only_under_the_owners_decision():
    """Finding of 2026-12-01: no site has a publish flag."""
    assert all("publish" not in site for site in recorded("locations.json")["groupsFull"])
    result, _, _ = replay(config(missing_publish_flag=None))
    assert result.locations == []
    assert "location not kept: publish flag missing (6 times)" in result.issues


def test_only_available_and_charging_are_read_without_a_decision():
    """Finding of 2026-12-01: four statuses are not OCPI 2.2.1 values."""
    sent = Counter(e["status"] for e in raw_evses())
    assert set(sent) == {
        f"EVSE_STATUS_ENUM_{s}"
        for s in ("AVAILABLE", "CHARGING", "OCCUPIED", "OFFLINE", "OUT_OF_SERVICE")
    } | {"EVSE_STATUS_ENUM_ILLEGALLY_BLOCKED"}
    result, _, _ = replay(config(nonstandard_statuses=None))
    shown = Counter(e.status for e in evses(result))
    known = sent["EVSE_STATUS_ENUM_AVAILABLE"], sent["EVSE_STATUS_ENUM_CHARGING"]
    assert (shown["available"], shown["charging"]) == known
    assert shown["unknown"] == len(raw_evses()) - sum(known)
    assert (
        "EVSE status 'EVSE_STATUS_ENUM_OUT_OF_SERVICE' is not an OCPI 2.2.1 value; "
        "recorded as unknown"
    ) in result.issues


def test_the_owners_status_decision_reads_two_of_the_four():
    """Owner's decision of 2026-12-01: OUT_OF_SERVICE out of order, OCCUPIED working; the
    other two stay unknown."""
    assert config().nonstandard_statuses.statuses == {
        "EVSE_STATUS_ENUM_OUT_OF_SERVICE": "out_of_order",
        "EVSE_STATUS_ENUM_OCCUPIED": "working",
    }
    result, _, _ = replay()
    shown = {e.evse_id: e.status for e in evses(result)}
    expected = {
        "EVSE_STATUS_ENUM_AVAILABLE": "available",
        "EVSE_STATUS_ENUM_CHARGING": "charging",
        "EVSE_STATUS_ENUM_OUT_OF_SERVICE": "out_of_order",
        "EVSE_STATUS_ENUM_OCCUPIED": "working",
        "EVSE_STATUS_ENUM_OFFLINE": "unknown",
        "EVSE_STATUS_ENUM_ILLEGALLY_BLOCKED": "unknown",
    }
    for evse in raw_evses():
        assert shown[evse["evseId"]] == expected[evse["status"]]


def test_a_status_decision_reads_the_value_as_sent():
    decision = NonstandardStatuses(
        decided=DECIDED,
        basis="Test only.",
        evidence_url=DATASET,
        statuses={"EVSE_STATUS_ENUM_OUT_OF_SERVICE": "out_of_order"},
    )
    result, _, _ = replay(config(nonstandard_statuses=decision))
    by_id = {e.evse_id: e.status for e in evses(result)}
    sent = {e["evseId"]: e["status"] for e in raw_evses()}
    for evse_id, status in sent.items():
        if status == "EVSE_STATUS_ENUM_OUT_OF_SERVICE":
            assert by_id[evse_id] == "out_of_order"


def test_connectors_are_type_2_sockets_or_cables_read_as_three_phase():
    """Finding of 2026-12-01: AC gives no number of phases. The owner decided on 2026-12-01
    to read it as single phase, then on 2026-12-02, from Qwello's public map (22 kW), as
    three phase (assumed_ac_phases)."""
    sent = {
        (c["voltage"], c["amperage"], c["connectorFormat"], c["powerType"])
        for e in raw_evses()
        for c in e["connectors"]
    }
    assert sent == {
        (230, 32, "CONNECTOR_FORMAT_ENUM_SOCKET", "POWER_TYPE_ENUM_AC"),
        (230, 16, "CONNECTOR_FORMAT_ENUM_CABLE", "POWER_TYPE_ENUM_AC"),
    }
    result, _, _ = replay()
    found = Counter((c.standard, c.format, c.power_type, c.max_kw) for c in connectors(result))
    assert set(found) == {
        ("IEC_62196_T2", "socket", "ac_3_phase", 22.08),
        ("IEC_62196_T2", "cable", "ac_3_phase", 11.04),
    }
    assert {c.max_kw_note for c in connectors(result)} == {
        "Worked out by this project as three phase: the feed says AC but gives no number of "
        "phases or power."
    }
    assert config().assumed_ac_phases.decided == dt.date(2026, 12, 2)
    # Without the decision, the power type and power are unknown.
    result, _, _ = replay(config(assumed_ac_phases=None))
    assert {(c.power_type, c.max_kw) for c in connectors(result)} == {("unknown", None)}
    assert any(
        "power_type 'POWER_TYPE_ENUM_AC' is not an OCPI 2.2.1 value" in i for i in result.issues
    )


def test_each_evse_gets_the_tariff_that_names_it_and_only_uk_tariffs_are_read():
    stations = recorded("tariffs.json")
    named = {i: s for s in stations for i in s["id"]}
    result, _, _ = replay()
    assert {s["currency"] for s in stations} == {"GBP", "EUR", "SEK"}
    assert {t.currency for t in result.tariffs} == {"GBP"}
    assert len(result.tariffs) == 6
    for evse in evses(result):
        tariff = PREFIX + sorted(named[evse.evse_id]["id"])[0]
        assert all(c.tariff_ids == [tariff] for c in evse.connectors)
    assert not any("named by no tariff" in i for i in result.issues)


def test_prices_show_per_kwh_and_per_hour_with_the_cap_said_in_words():
    """Without a VAT decision the prices say VAT is not stated."""
    result, _, _ = replay()
    shown = Counter(describe_tariff(t).text for t in result.tariffs)
    assert shown == {
        "42p per kWh, plus £1.20 per hour charging (excluding VAT, VAT not stated)": 3,
        "32.5p per kWh, plus £1.20 per hour charging (excluding VAT, VAT not stated)": 2,
        "38p per kWh, plus £1.20 per hour charging (excluding VAT, VAT not stated)": 1,
    }
    assert {t.alt_text for t in result.tariffs} == {"Charge per minute capped from 21:00 to 07:00"}
    (tariff,) = [t for t in result.tariffs if t.id == PREFIX + "GBQWCE7F4P411"]
    windows = [(e.restrictions.start_time, e.restrictions.end_time) for e in tariff.elements]
    assert [str(w) for w in windows] == ["('07:00', '21:00')", "('21:00', '07:00')"]


def test_the_owners_decision_reads_the_prices_as_including_vat_as_published():
    """The owner decided on 2026-12-02, from Qwello's public map, that its prices already
    include VAT and keep their published figure: 32.5p stays 32.5p (vat_unstated_in_price)."""
    decision = config().vat_unstated_in_price
    assert decision.decided == dt.date(2026, 12, 2)
    assert decision.evidence_url == "https://qwello.eu/en/map"
    result, _, _ = replay()
    shown = Counter(
        describe_tariff(t, added_vat=VAT_UNSTATED_IN_PRICE).text for t in result.tariffs
    )
    note = "including VAT (read as already in the feed's price)"
    assert shown == {
        f"42p per kWh, plus £1.20 per hour charging {note}": 3,
        f"32.5p per kWh, plus £1.20 per hour charging {note}": 2,
        f"38p per kWh, plus £1.20 per hour charging {note}": 1,
    }


def station(**tariff) -> dict:
    chunk = {
        "costPerKwh": {"significand": 42, "power": -2},
        "costPerMinute": {"significand": 2, "power": -2},
        "time": {"start": 420, "end": 1260},
    }
    return {
        "id": ["GBQWCEX2", "GBQWCEX1"],
        "currency": "GBP",
        "tariff": {"version": "V2", "chunks": [chunk], "gracePeriodMinutes": 0, **tariff},
    }


def test_a_tariff_is_named_after_its_first_evse_id_and_a_cap_of_0_is_no_cap():
    record = qwello.ocpi_tariff(station())
    assert record["id"] == "GBQWCEX1" and "tariff_alt_text" not in record
    (element,) = record["elements"]
    assert element["price_components"] == [
        {"type": "ENERGY", "price": 0.42, "step_size": 1},
        {"type": "TIME", "price": 1.2, "step_size": 1},
    ]
    chunk = {**station()["tariff"]["chunks"][0], "maxCostTime": {"significand": 0, "power": 1}}
    assert "tariff_alt_text" not in qwello.ocpi_tariff(station(chunks=[chunk]))


@pytest.mark.parametrize(
    ("tariff", "message"),
    [
        ({"version": "V3"}, "version 'V3' is not read"),
        ({"gracePeriodMinutes": 5}, "grace period of 5 minutes not read"),
        ({"chunks": []}, "no chunks"),
        ({"chunks": [{"costPerKwh": {"significand": -1, "power": 0}}]}, "below zero"),
        ({"chunks": [{"costPerKwh": 0.42}]}, "not a significand and power"),
        (
            {"chunks": [{"costPerKwh": {"significand": 1}, "time": {"start": 60, "end": 60}}]},
            "starts and ends together",
        ),
    ],
)
def test_a_tariff_of_another_shape_is_not_guessed(tariff, message):
    with pytest.raises(ValueError, match=message):
        qwello.ocpi_tariff(station(**tariff))


def test_a_site_without_a_uuid_is_skipped():
    with pytest.raises(ValueError, match="no uuid"):
        qwello.ocpi_location({"latitude": 52.0}, {}, IssueLog())


def test_a_status_prefix_is_taken_off_only_for_an_ocpi_status():
    issues = IssueLog()
    assert qwello._status("EVSE_STATUS_ENUM_AVAILABLE", issues) == "AVAILABLE"
    assert qwello._status("EVSE_STATUS_ENUM_OFFLINE", issues) == "EVSE_STATUS_ENUM_OFFLINE"
    assert qwello._status(None, issues) is None
    assert issues.lines() == []


def test_a_status_the_log_cannot_repeat_is_read_as_unknown_without_its_name():
    """The run log refuses accusatory words, so the blocked status is never named in it."""
    issues = IssueLog()
    assert qwello._status("EVSE_STATUS_ENUM_ILLEGALLY_BLOCKED", issues) == "UNKNOWN"
    assert issues.lines() == [
        "EVSE status is not an OCPI 2.2.1 value and its name is not repeated in this log; "
        "recorded as unknown"
    ]
    result, _, _ = replay()
    assert not any("ILLEGAL" in line.upper() for line in result.issues)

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
from pipeline.pricing import describe_tariff
from pipeline.registry import load_registry
from schema.operator import MissingPublishFlag, NonstandardStatuses, OperatorConfig

FIXTURES = Path(__file__).parent / "fixtures" / "qwello"
PREFIX = "qwello:GB:QWC:"
DATASET = (
    "https://api.qwello.eu/springspinne/v1/locations_groups"
    "?format=PUBLIC_DATA_FORMAT_FULL&country=gbr"
)
TARIFF_FILE = (
    "https://tariff-locations-file-production.s3.eu-central-1.amazonaws.com/tariff-view.json"
)
REDFERN_CLOSE = PREFIX + "91af8bea-f6bc-4bec-9e68-597173ef36b5"
LONDON_WALL = PREFIX + "6684926c-b510-4e36-aa11-56d3bcbfc630"
DECIDED = dt.date(2026, 12, 1)


def config(**update) -> OperatorConfig:
    """Qwello's operator file. Its sites have no publish flag, so until the owner's decision
    is recorded there, the tests add one to see the sites converted."""
    cfg = load_registry()["qwello"]
    if cfg.missing_publish_flag is None and "missing_publish_flag" not in update:
        update["missing_publish_flag"] = MissingPublishFlag(
            decided=DECIDED, basis="Test only.", evidence_url=DATASET
        )
    return cfg.model_copy(update=update)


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
    (site,) = [loc for loc in result.locations if loc.id == REDFERN_CLOSE]
    assert (site.address.street, site.address.city, site.address.postal_code) == (
        "37 Redfern Close",
        "Solihull",
        "B92 8SJ",
    )
    assert site.address.country == "GBR" and site.name is None
    assert site.opening_hours.twenty_four_seven
    assert site.last_updated == dt.datetime(2026, 12, 1, 15, 6, 49, tzinfo=dt.UTC)
    (car_park,) = [loc for loc in result.locations if loc.id == LONDON_WALL]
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


def test_connectors_are_type_2_sockets_or_cables_with_power_unknown():
    """Finding of 2026-12-01: AC gives no number of phases."""
    result, _, _ = replay()
    found = Counter((c.standard, c.format, c.power_type, c.max_kw) for c in connectors(result))
    assert set(found) == {
        ("IEC_62196_T2", "socket", "unknown", None),
        ("IEC_62196_T2", "cable", "unknown", None),
    }
    sent = {
        (c["voltage"], c["amperage"], c["connectorFormat"])
        for e in raw_evses()
        for c in e["connectors"]
    }
    assert sent == {
        (230, 32, "CONNECTOR_FORMAT_ENUM_SOCKET"),
        (230, 16, "CONNECTOR_FORMAT_ENUM_CABLE"),
    }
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
    assert qwello._status("EVSE_STATUS_ENUM_AVAILABLE") == "AVAILABLE"
    assert qwello._status("EVSE_STATUS_ENUM_OFFLINE") == "EVSE_STATUS_ENUM_OFFLINE"
    assert qwello._status(None) is None

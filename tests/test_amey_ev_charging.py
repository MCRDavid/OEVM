"""Amey EV Charging publishes one pair of OCPI 2.2.1 files per council area on Fuuse's host,
read by the ocpi_221 adapter through more_endpoints (no network)."""

from collections import Counter
from pathlib import Path

from adapters.http import PoliteClient, operator_hosts
from adapters.ocpi_221 import fetch
from adapters.replay import ReplayTransport
from pipeline.health import in_uk
from pipeline.pricing import describe_tariff
from pipeline.registry import load_registry
from pipeline.tariffs import price_locations, withheld_free_tariffs

FIXTURES = Path(__file__).parent / "fixtures" / "amey_ev_charging"
# Each area's address, with "location" or "tariff" added, as Amey's open data page links it.
AREAS = [
    "https://api.fuuse.io/opendata/75fadbe8-1873-473c-a901-5c2e8ccb0562/",  # Trafford
    "https://api.fuuse.io/opendata/7955a9cd-44c2-4b98-a79e-416a2afeda7b/",  # Manchester
    "https://api.fuuse.io/opendata/933989b8-cae6-4d7e-a423-8b6584ffbc2d/",  # Walsall
]
TRAINING_TARIFF = "e464bf13-3a88-42a8-b76c-bca7ca9adc62"


def replay():
    config = load_registry()["amey_ev_charging"]
    transport = ReplayTransport(FIXTURES)
    with PoliteClient(config, transport=transport, sleep=lambda _s: None) as client:
        return fetch(config, client), transport


def test_every_area_file_is_read_once_on_one_host():
    result, transport = replay()
    assert transport.requested == [f"{area}location" for area in AREAS] + [
        f"{area}tariff" for area in AREAS
    ]
    assert result.complete
    assert result.modules["locations"].total_reported == 17
    assert result.issues == []
    assert operator_hosts(load_registry()["amey_ev_charging"]) == {"api.fuuse.io"}


def test_each_location_keeps_the_file_it_came_from():
    result, _ = replay()
    sources = Counter(str(loc.provenance.source_url) for loc in result.locations)
    assert sources == Counter(
        {f"{AREAS[0]}location": 6, f"{AREAS[1]}location": 5, f"{AREAS[2]}location": 6}
    )
    tariff_sources = Counter(str(t.provenance.source_url) for t in result.tariffs)
    assert tariff_sources == Counter(
        {f"{AREAS[0]}tariff": 2, f"{AREAS[1]}tariff": 2, f"{AREAS[2]}tariff": 1}
    )


def test_recorded_locations_convert_faithfully():
    result, _ = replay()
    assert len(result.locations) == 17
    # The records carry no country_code or party_id, so the ids say unknown.
    assert all(loc.id.startswith("amey_ev_charging:unknown:unknown:") for loc in result.locations)
    assert all(in_uk(loc) for loc in result.locations)
    statuses = Counter(e.status for loc in result.locations for e in loc.evses)
    assert statuses == Counter(
        {"available": 15, "charging": 3, "inoperative": 2, "out_of_order": 1}
    )
    connectors = [c for loc in result.locations for e in loc.evses for c in e.connectors]
    assert len(connectors) == 21
    assert {c.standard for c in connectors} == {"IEC_62196_T2"}
    assert {c.power_type for c in connectors} == {"ac_1_phase", "ac_3_phase"}
    assert {c.max_kw for c in connectors} >= {5.0, 7.0, 22.0}


def test_prices_given_as_strings_have_the_stated_vat_added():
    result, _ = replay()
    shown = {t.id.rsplit(":", 1)[-1]: describe_tariff(t) for t in result.tariffs}
    priced = {k: s for k, s in shown.items() if k != TRAINING_TARIFF}
    assert len(priced) == 4
    # 0.3750 plus the stated 20% VAT.
    assert all(s.state == "priced" and "45p per kWh" in s.text for s in priced.values())


def test_connectors_that_name_no_tariff_stay_unpriced():
    result, _ = replay()
    known = {t.id for t in result.tariffs}
    connectors = [c for loc in result.locations for e in loc.evses for c in e.connectors]
    without = [c for c in connectors if not c.tariff_ids]
    assert len(without) == 5
    assert {t for c in connectors for t in c.tariff_ids} <= known


def test_amey_records_its_source_and_terms():
    config = load_registry()["amey_ev_charging"]
    assert config.enabled and config.adapter == "ocpi_221" and config.auth.method == "none"
    assert len(config.more_endpoints) == 2
    assert config.licence.checked.isoformat() == "2026-12-20"
    assert "standing rule" in config.licence.basis
    assert config.rate_limit.min_seconds_between_requests == 31
    assert any(s.url == "https://evc.amey.co.uk/open-data-access" for s in config.sources)
    # Only the plain addresses on Fuuse's host are used, never the page's wrapped links.
    assert all(url.startswith("https://api.fuuse.io/opendata/") for url in config.feed_urls())


def test_the_training_tariff_shows_price_unknown_by_the_owners_decision():
    config = load_registry()["amey_ev_charging"]
    result, _ = replay()
    assert config.zero_price_tariffs.tariff_ids == [TRAINING_TARIFF]
    withheld = withheld_free_tariffs(result.tariffs, config.zero_price_tariffs.tariff_ids)
    zero = [t for t in result.tariffs if t.price_state == "free_confirmed"]
    assert len(zero) == 1 and {t.id for t in zero} == withheld
    # As published it would read "Free"; the owner's decision (ADR 0038) withholds that.
    assert describe_tariff(zero[0]).text == "Free"
    assert describe_tariff(zero[0], zero_price_withheld=True).text == "Price unknown"
    prices = price_locations(result.locations, result.tariffs, {}, withheld)
    assert len(prices) == 21
    assert "Free" not in {p.text for p in prices}
    training = [p for p in prices if zero[0].id in p.tariff_ids]
    assert training and all(p.text == "Price unknown" for p in training)
    assert any("training" in f.summary.lower() for f in config.findings)

"""Osprey Charging's open data API, read by adapters/osprey.py (no network)."""

import base64
import json
from collections import Counter
from pathlib import Path

import httpx
import pytest

from adapters import osprey
from adapters.http import FeedError
from adapters.replay import ReplayTransport
from pipeline import refresh, run
from pipeline.geography import place_in_uk
from pipeline.plans import load_providers
from pipeline.pricing import describe_tariff
from pipeline.registry import load_registry

FIXTURES = Path(__file__).parent / "fixtures" / "osprey"
URL = "https://apigw.ospreycharging.co.uk/portal/backend/opendata/ocpi221"
TARIFF = "GBOSPTBSGXSYESAWWHSJFWEYWTUJJOFWBEE"
# Made-up credentials: the real ones are GitHub Actions secrets only.
USERNAME = "someone@example.invalid"
PASSWORD = "not-a-real-password"  # pragma: allowlist secret


class HeaderRecorder(ReplayTransport):
    """Replays the fixtures and keeps the authorisation header of each request."""

    def __init__(self, directory: Path):
        super().__init__(directory)
        self.authorization: list[str | None] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.authorization.append(request.headers.get("authorization"))
        return super().handle_request(request)


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("OSPREY_USERNAME", USERNAME)
    monkeypatch.setenv("OSPREY_PASSWORD", PASSWORD)


def replay():
    config = load_registry()["osprey"]
    transport = HeaderRecorder(FIXTURES)
    result = run.run_operator(config, transport=transport, sleep=lambda _s: None)
    return result, transport


def location(result, ocpi_id: str):
    (found,) = [loc for loc in result.locations if loc.id == f"osprey:GB:OSP:{ocpi_id}"]
    return found


def connectors(result):
    return [c for loc in result.locations for e in loc.evses for c in e.connectors]


def test_one_request_with_basic_sign_in_reads_every_location_and_tariff():
    result, transport = replay()
    assert transport.requested == [URL]
    expected = base64.b64encode(f"{USERNAME}:{PASSWORD}".encode()).decode()
    assert transport.authorization == [f"Basic {expected}"]
    assert result.complete and result.issues == []
    assert result.requests == 1
    assert len(result.locations) == 5 and len(result.tariffs) == 1


def test_recorded_locations_convert_faithfully():
    result, _ = replay()
    assert all(loc.id.startswith("osprey:GB:OSP:GB-OSP-") for loc in result.locations)
    statuses = Counter(e.status for loc in result.locations for e in loc.evses)
    assert set(statuses) == {"available", "charging", "out_of_order", "inoperative", "unknown"}
    kinds = Counter((c.power_type, c.standard) for c in connectors(result))
    assert set(kinds) == {
        ("ac_1_phase", "IEC_62196_T2"),
        ("ac_3_phase", "IEC_62196_T2"),
        ("dc", "IEC_62196_T2_COMBO"),
        ("dc", "CHADEMO"),
    }
    assert all(c.max_kw for c in connectors(result))
    for loc in result.locations:
        point = loc.coordinates
        assert place_in_uk(point.latitude, point.longitude, loc.address.postal_code), loc.id


def test_long_ids_and_a_missing_time_zone_are_read_as_sent():
    """Finding of 2026-12-01: ids longer than OCPI's 36 characters, one location with no
    time_zone."""
    result, _ = replay()
    brentwood = location(result, "GB-OSP-17ceda89af864484b6ae3b9aa646e082")
    assert brentwood.name == "Brentwood Town Hall Slows"
    assert brentwood.time_zone is None and brentwood.opening_hours.twenty_four_seven
    assert all(len(c.id) > 36 for c in connectors(result))


def test_the_camel_case_tariff_is_read_with_its_ocpi_names_and_values_unchanged():
    """Finding of 2026-12-01: priceComponents, stepSize and lastUpdated."""
    raw = json.loads((FIXTURES / "data.json").read_text(encoding="utf-8"))
    (sent,) = raw["response"]["body"]["tariffs"]
    assert "priceComponents" in sent["elements"][0] and "lastUpdated" in sent
    assert "country_code" not in sent and "party_id" not in sent
    result, _ = replay()
    (tariff,) = result.tariffs
    assert tariff.id == f"osprey:GB:OSP:{TARIFF}"
    components = tariff.elements[0].price_components
    assert [(p.type, p.price, p.vat, p.step_size) for p in components] == [
        ("energy", 0.7416666667, 20.0, 1),
        ("time", 0.0, 20.0, 1),
        ("parking_time", 0.0, 20.0, 1),
        ("flat", 0.0, 20.0, 1),
    ]
    assert tariff.last_updated is not None


def test_every_connector_names_the_one_tariff_shown_at_89p_including_vat():
    """Finding of 2026-12-01: Osprey's reply says no connector names the tariff, but every
    one does; its price with the stated VAT is the contactless price."""
    result, _ = replay()
    assert {tuple(c.tariff_ids) for c in connectors(result)} == {(f"osprey:GB:OSP:{TARIFF}",)}
    (tariff,) = result.tariffs
    shown = describe_tariff(tariff)
    assert tariff.currency == "GBP" and shown.state == "priced"
    assert shown.text == "89p per kWh including VAT"


def test_the_details_say_paying_in_the_app_is_cheaper_without_a_price():
    (osprey_provider,) = [p for p in load_providers().values() if p.id == "osprey"]
    (entry,) = osprey_provider.cheaper_direct
    assert entry.pay_by == "in the Osprey app" and entry.cheaper_than == "paying by contactless"
    assert not entry.needs_subscription and not entry.only_where_dc
    assert str(entry.source.checked) == "2026-12-01"


def test_snake_case_never_overwrites_a_name_the_feed_also_gives():
    sent = {"stepSize": 1, "step_size": 5, "priceComponents": [{"minKwh": 2}], "id": "A"}
    assert osprey.snake_case_keys(sent) == {
        "stepSize": 1,
        "step_size": 5,
        "price_components": [{"min_kwh": 2}],
        "id": "A",
    }


def test_a_response_without_the_lists_fails_clearly():
    config = load_registry()["osprey"]
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"data": []}))
    with pytest.raises(FeedError, match="returned no list of 'locations'"):
        run.run_operator(config, transport=transport, sleep=lambda _s: None)


def test_the_hourly_refresh_makes_the_one_request_and_reads_statuses_only():
    config = load_registry()["osprey"]
    assert refresh.refreshable(config)
    transport = HeaderRecorder(FIXTURES)
    result = refresh.refresh_operator(config, transport=transport, sleep=lambda _s: None)
    assert transport.requested == [URL]
    assert result.complete and result.requests == 1
    evses = [e for found in result.statuses.values() for e in found]
    assert len(result.statuses) == 5 and len(evses) == 19


def test_the_fixtures_hold_no_credential_or_the_projects_address():
    for path in FIXTURES.glob("*"):
        text = path.read_text(encoding="utf-8").lower()
        assert "authorization" not in text and "password:" not in text, path.name
        assert "protonmail" not in text and "openevmap" not in text, path.name


def test_osprey_records_its_key_basic_sign_in_and_the_projects_own_gap():
    config = load_registry()["osprey"]
    assert config.enabled and config.adapter == "custom"
    assert config.engagement.status == "key_on_request"
    assert str(config.access_requested) == str(config.access_granted) == "2026-12-01"
    assert config.auth.method == "basic"
    assert config.auth.secret_names == ("OSPREY_USERNAME", "OSPREY_PASSWORD")
    assert config.rate_limit.limits == []  # Osprey states no limit
    assert config.rate_limit.min_seconds_between_requests == 2
    assert config.endpoints["locations"].url == config.endpoints["tariffs"].url == URL
    assert (config.ocpi_country_code, config.ocpi_party_id) == ("GB", "OSP")
    assert config.licence.name == "OGL-3.0" and str(config.licence.checked) == "2026-12-01"
    evidence = Path(__file__).parents[1] / "evidence" / "osprey" / "2026-12-01-reply-email.md"
    text = evidence.read_text(encoding="utf-8").lower()
    assert "protonmail" not in text and "openevmap" not in text

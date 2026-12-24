"""Tests for the ocpi_221 adapter. No test touches the network.

Recorded char.gy responses in tests/fixtures/chargy/ cover real paging and data.
Made-up responses (httpx.MockTransport, example.invalid) cover failures and edge cases.
"""

import base64
import json
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from adapters.http import FeedError, PoliteClient, operator_hosts
from adapters.ocpi_221 import fetch
from adapters.ocpi_221.client import fetch_module
from adapters.ocpi_221.normalise import IssueLog, location_from_ocpi, parse_ocpi_datetime
from adapters.replay import ReplayTransport
from pipeline import run
from pipeline.registry import load_registry
from schema.operator import OperatorConfig

CHARGY_FIXTURES = Path(__file__).parent / "fixtures" / "chargy"
NOW = datetime(2026, 10, 7, 22, 40, tzinfo=UTC)
EXAMPLE = "https://example.invalid/ocpi"
# Names of environment variables used as fake secrets in the key tests.
HEADER_ENV_NAME = "EXAMPLE_OPERATOR_TOKEN"
PARAM_ENV_NAME = "EXAMPLE_OPERATOR_KEY"
USERNAME_ENV_NAME = "EXAMPLE_OPERATOR_USERNAME"
PASSWORD_ENV_NAME = "EXAMPLE_OPERATOR_PASSWORD"  # pragma: allowlist secret
BASIC_AUTH = {
    "method": "basic",
    "username_secret_name": USERNAME_ENV_NAME,
    "secret_name": PASSWORD_ENV_NAME,  # pragma: allowlist secret
}


@pytest.fixture
def chargy() -> OperatorConfig:
    return load_registry()["chargy"]


def make_config(**overrides) -> OperatorConfig:
    data = {
        "id": "example_operator",
        "display_name": "Example Operator",
        "ocpi_country_code": "GB",
        "ocpi_party_id": "EXA",
        "adapter": "ocpi_221",
        "base_url": EXAMPLE,
        "auth": {"method": "none"},
        "rate_limit": {"min_seconds_between_requests": 2},
        "supports_single_location": "unknown",
        "cors": "unknown",
        "engagement": {"status": "unknown"},
        "enabled": False,
    }
    data.update(overrides)
    return OperatorConfig.model_validate(data)


def ocpi_body(data: list) -> dict:
    return {"data": data, "status_code": 1000, "status_message": "Success", "timestamp": "x"}


def raw_location(location_id: str = "LOC1", **overrides) -> dict:
    location = {
        "country_code": "GB",
        "party_id": "EXA",
        "id": location_id,
        "publish": True,
        "address": "1 Example Street",
        "city": "Exampletown",
        "country": "GBR",
        "coordinates": {"latitude": "52.00000", "longitude": "-1.00000"},
        "time_zone": "Europe/London",
        "evses": [
            {
                "uid": "E1",
                "status": "AVAILABLE",
                "last_updated": "2026-10-07T10:00:00Z",
                "connectors": [
                    {
                        "id": "1",
                        "standard": "IEC_62196_T2",
                        "format": "SOCKET",
                        "power_type": "AC_3_PHASE",
                        "max_voltage": 230,
                        "max_amperage": 32,
                        "tariff_ids": ["T1"],
                    }
                ],
            }
        ],
        "last_updated": "2026-10-07T10:00:00Z",
    }
    location.update(overrides)
    return location


class Recorder:
    """Records sleeps, so tests run instantly and can check the delays asked for."""

    def __init__(self) -> None:
        self.sleeps: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.sleeps.append(seconds)


def client_for(config, handler, sleep=None) -> PoliteClient:
    return PoliteClient(
        config, transport=httpx.MockTransport(handler), sleep=sleep or Recorder(), clock=lambda: 0
    )


def serve_pages(pages: dict[str, httpx.Response]):
    """A MockTransport handler serving fixed responses by URL; unknown URLs fail the test."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert url in pages, f"unexpected request {url}"
        return pages[url]

    return handler


# Replaying the recorded char.gy responses


def test_replays_recorded_chargy_pages(chargy):
    transport = ReplayTransport(CHARGY_FIXTURES)
    with PoliteClient(chargy, transport=transport, sleep=Recorder()) as client:
        result = fetch(chargy, client, page_size=2, max_pages=2, now=NOW)

    assert transport.requested == [
        "https://char.gy/open-ocpi/locations?limit=2",
        "https://char.gy/open-ocpi/locations?limit=2&offset=2",
        "https://char.gy/open-ocpi/tariffs?limit=2",
        "https://char.gy/open-ocpi/tariffs?limit=2&offset=2",
    ]
    assert len(result.locations) == 4
    assert len(result.tariffs) == 3
    assert result.modules["locations"].total_reported == 5946
    assert result.modules["locations"].complete is False  # stopped by max_pages
    assert result.modules["tariffs"].complete is True  # last page has no Link
    assert result.complete is False


def test_date_from_is_sent_and_an_empty_result_is_complete(chargy):
    since = datetime(2026, 10, 7, 21, 0, tzinfo=UTC)
    transport = ReplayTransport(CHARGY_FIXTURES)
    with PoliteClient(chargy, transport=transport, sleep=Recorder()) as client:
        tariffs = fetch_module(
            client, "tariffs", "https://char.gy/open-ocpi/tariffs", date_from=since, page_size=2
        )
        locations = fetch_module(
            client,
            "locations",
            "https://char.gy/open-ocpi/locations",
            date_from=since,
            page_size=2,
            max_pages=1,
        )
    assert tariffs.records == [] and tariffs.complete is True
    assert locations.total_reported == 551
    assert all("date_from=2026-10-07T21:00:00Z" in url for url in transport.requested)


def test_recorded_chargy_data_converts_faithfully(chargy):
    with PoliteClient(chargy, transport=ReplayTransport(CHARGY_FIXTURES), sleep=Recorder()) as c:
        result = fetch(chargy, c, page_size=2, max_pages=2, now=NOW)
    raw = json.loads((CHARGY_FIXTURES / "locations_page1.json").read_text())
    raw_location_0 = raw["response"]["body"]["data"][0]
    raw_connector = raw_location_0["evses"][0]["connectors"][0]

    location = result.locations[0]
    connector = location.evses[0].connectors[0]
    assert location.id == f"chargy:GB:CGY:{raw_location_0['id']}"
    assert location.coordinates.latitude == float(raw_location_0["coordinates"]["latitude"])
    assert connector.standard == raw_connector["standard"]
    expected_kw = round(raw_connector["max_voltage"] * raw_connector["max_amperage"] / 1000, 2)
    assert connector.power_type == "ac_1_phase" and connector.max_kw == expected_kw
    assert location.provenance.source_url == "https://char.gy/open-ocpi/locations"
    assert location.provenance.licence == "OGL-3.0"
    assert location.provenance.fetched_at == NOW

    # char.gy uses "WORKING", which is not an OCPI status. It is shown as working (free or
    # in use not stated) only by the owner's decision in operators/chargy.yaml.
    assert raw_location_0["evses"][0]["status"] == "WORKING"
    assert location.evses[0].status == "working"
    assert any("'WORKING' is not an OCPI 2.2.1 value" in issue for issue in result.issues)

    # Every tariff a connector refers to is one of the fetched tariffs, with the same id form.
    tariff_ids = {t.id for t in result.tariffs}
    assert set(connector.tariff_ids) <= tariff_ids


NONSTANDARD = {
    "decided": "2026-10-09",
    "basis": "The feed uses WORKING and FAULTED; the owner chose how they are shown.",
    "evidence_url": "https://example.invalid/ocpi/locations",
    "statuses": {"WORKING": "working", "FAULTED": "out_of_order"},
}


def evse_status(config: OperatorConfig, status: str) -> str:
    raw = raw_location()
    raw["evses"][0]["status"] = status
    location = location_from_ocpi(
        raw, config, source_url=EXAMPLE, fetched_at=NOW, issues=IssueLog()
    )
    return location.evses[0].status


def test_statuses_outside_ocpi_are_unknown_without_the_owners_decision():
    config = make_config()
    assert evse_status(config, "WORKING") == "unknown"
    assert evse_status(config, "FAULTED") == "unknown"


def test_statuses_outside_ocpi_are_read_as_the_owner_decided():
    config = make_config(nonstandard_statuses=NONSTANDARD)
    assert evse_status(config, "WORKING") == "working"
    assert evse_status(config, "FAULTED") == "out_of_order"
    assert evse_status(config, "PREPARING") == "unknown"  # not in the decision
    assert evse_status(config, "AVAILABLE") == "available"


@pytest.mark.parametrize(
    ("statuses", "message"),
    [
        ({"AVAILABLE": "out_of_order"}, "is an OCPI 2.2.1 status"),
        ({"outoforder": "working"}, "is an OCPI 2.2.1 status"),
        ({"FREE": "available"}, "statuses.FREE"),  # never read as available
        ({"BUSY": "charging"}, "statuses.BUSY"),  # nor as in use
        ({}, "statuses"),
    ],
)
def test_a_nonstandard_reading_can_never_claim_more_than_the_feed_says(statuses, message):
    with pytest.raises(ValidationError, match=message):
        make_config(nonstandard_statuses={**NONSTANDARD, "statuses": statuses})


def test_recorded_chargy_tariffs_keep_what_was_published(chargy):
    with PoliteClient(chargy, transport=ReplayTransport(CHARGY_FIXTURES), sleep=Recorder()) as c:
        result = fetch(chargy, c, page_size=2, max_pages=2, now=NOW)
    currencies = sorted(t.currency for t in result.tariffs)
    assert currencies == ["EUR", "GBP", "USD"]  # recorded as published, never "corrected"
    timed = next(t for t in result.tariffs if len(t.elements) == 3)
    assert timed.price_state == "priced"
    assert timed.elements[1].restrictions.day_of_week[0] == "monday"
    assert all(c.vat is None for e in timed.elements for c in e.price_components)


# Paging edge cases


def test_offset_is_used_when_there_is_no_link_header():
    config = make_config()
    url = f"{EXAMPLE}/locations"
    pages = {
        url: httpx.Response(200, headers={"X-Total-Count": "3"}, json=ocpi_body([{}, {}])),
        f"{url}?offset=2": httpx.Response(
            200, headers={"X-Total-Count": "3"}, json=ocpi_body([{}])
        ),
    }
    with client_for(config, serve_pages(pages)) as client:
        result = fetch_module(client, "locations", url)
    assert len(result.records) == 3 and result.complete


def test_a_next_link_to_another_site_is_refused():
    config = make_config()
    url = f"{EXAMPLE}/locations"
    link = '<https://elsewhere.invalid/locations?offset=1>; rel="next"'
    pages = {url: httpx.Response(200, headers={"Link": link}, json=ocpi_body([{}]))}
    with client_for(config, serve_pages(pages)) as client, pytest.raises(FeedError, match="leaves"):
        fetch_module(client, "locations", url)


def test_a_link_back_to_the_same_page_does_not_loop_forever():
    config = make_config()
    url = f"{EXAMPLE}/locations"
    pages = {
        url: httpx.Response(200, headers={"Link": f'<{url}>; rel="next"'}, json=ocpi_body([{}]))
    }
    with client_for(config, serve_pages(pages)) as client, pytest.raises(FeedError, match="paging"):
        fetch_module(client, "locations", url)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(404, json={}), "HTTP 404"),
        (httpx.Response(200, content=b"<html>"), "did not return JSON"),
        (httpx.Response(200, json=[1, 2]), "OCPI response object"),
        (
            httpx.Response(200, json={"status_code": 2001, "status_message": "Invalid"}),
            "OCPI status 2001",
        ),
        (httpx.Response(200, json={"status_code": 1000, "data": {}}), "no list of records"),
    ],
    ids=["http-404", "not-json", "not-ocpi", "ocpi-error", "data-not-a-list"],
)
def test_bad_responses_raise_feed_errors(response, message):
    config = make_config()
    url = f"{EXAMPLE}/locations"
    with (
        client_for(config, serve_pages({url: response})) as client,
        pytest.raises(FeedError, match=message),
    ):
        fetch_module(client, "locations", url)


# Feeds whose records are OCPI but whose wrapper is not (response_envelope: data_list)


def plain_body(data, **extra) -> dict:
    return {"name": "OK", "message": "ok", "data": data, "error": None, **extra}


def test_a_wrapper_without_status_code_is_refused_by_default():
    config = make_config()
    url = f"{EXAMPLE}/locations"
    pages = {url: httpx.Response(200, json=plain_body([{}]))}
    with (
        client_for(config, serve_pages(pages)) as client,
        pytest.raises(FeedError, match="OCPI response object"),
    ):
        fetch_module(client, "locations", url)


def test_data_list_accepts_a_wrapper_without_status_code():
    config = make_config()
    url = f"{EXAMPLE}/locations"
    pages = {url: httpx.Response(200, json=plain_body([{}, {}]))}
    with client_for(config, serve_pages(pages)) as client:
        result = fetch_module(client, "locations", url, envelope="data_list")
    assert len(result.records) == 2 and result.complete


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (plain_body([], error="Server error", message="failed"), "returned an error: failed"),
        ({"name": "OK", "data": {}}, "no list of records"),
        ({"status_code": 2001, "status_message": "Invalid", "data": []}, "OCPI status 2001"),
        ([1, 2], "OCPI response object"),
    ],
    ids=["error-set", "data-not-a-list", "status-code-still-checked", "not-an-object"],
)
def test_data_list_still_rejects_bad_responses(body, message):
    config = make_config()
    url = f"{EXAMPLE}/locations"
    with (
        client_for(config, serve_pages({url: httpx.Response(200, json=body)})) as client,
        pytest.raises(FeedError, match=message),
    ):
        fetch_module(client, "locations", url, envelope="data_list")


def test_response_envelope_only_applies_to_ocpi_221():
    with pytest.raises(ValidationError, match="response_envelope"):
        make_config(adapter="custom", response_envelope="data_list")


# One URL answering every module (response_envelope: by_module)


def by_module_config(**overrides) -> OperatorConfig:
    url = f"{EXAMPLE}/data"
    endpoint = {"url": url, "status": "needs_testing"}
    endpoints = {"locations": endpoint, "tariffs": endpoint}
    return make_config(response_envelope="by_module", endpoints=endpoints, **overrides)


def test_by_module_requests_the_shared_url_once_and_reads_each_module():
    config = by_module_config()
    url = f"{EXAMPLE}/data"
    body = {"data": {"locations": ocpi_body([raw_location()]), "tariffs": ocpi_body([])}}
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, json=body)

    with client_for(config, handler) as client:
        result = fetch(config, client)
    assert requested == [url]
    assert result.complete
    assert [loc.id for loc in result.locations] == ["example_operator:GB:EXA:LOC1"]
    assert result.tariffs == []


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"data": {"locations": ocpi_body([])}}, "no 'tariffs' object"),
        ({"data": [{}]}, "no 'tariffs' object"),
        (
            {"data": {"tariffs": {"status_code": 2001, "status_message": "Invalid", "data": []}}},
            "OCPI status 2001",
        ),
        ({"data": {"tariffs": {"data": []}}}, "OCPI response object"),
    ],
    ids=["module-missing", "data-not-an-object", "status-code-checked", "no-status-code"],
)
def test_by_module_still_checks_each_modules_response(body, message):
    config = by_module_config()
    url = f"{EXAMPLE}/data"
    with (
        client_for(config, serve_pages({url: httpx.Response(200, json=body)})) as client,
        pytest.raises(FeedError, match=message),
    ):
        fetch_module(client, "tariffs", url, envelope="by_module")


def test_by_module_needs_one_url_for_locations_and_tariffs():
    with pytest.raises(ValidationError, match="by_module needs one URL"):
        make_config(response_envelope="by_module")
    with pytest.raises(ValidationError, match="by_module needs one URL"):
        make_config(
            response_envelope="by_module",
            endpoints={
                "locations": {"url": f"{EXAMPLE}/locations", "status": "needs_testing"},
                "tariffs": {"url": f"{EXAMPLE}/tariffs", "status": "needs_testing"},
            },
        )


# Several files per operator (more_endpoints)


def site_pair(site: str) -> dict:
    return {
        "locations": {"url": f"{EXAMPLE}/{site}/location", "status": "needs_testing"},
        "tariffs": {"url": f"{EXAMPLE}/{site}/tariff", "status": "needs_testing"},
    }


def per_site_config(**overrides) -> OperatorConfig:
    settings = {
        "endpoints": site_pair("site1"),
        "more_endpoints": [site_pair("site2"), site_pair("site3")],
        "licence": {"name": "OGL-3.0", "basis": "test", "checked": "2026-10-07"},
    }
    return make_config(**{**settings, **overrides})


def raw_tariff(tariff_id: str) -> dict:
    return {
        "country_code": "GB",
        "party_id": "EXA",
        "id": tariff_id,
        "currency": "GBP",
        "elements": [{"price_components": [{"type": "ENERGY", "price": 0.5, "step_size": 1}]}],
        "last_updated": "2026-10-07T10:00:00Z",
    }


def per_site_pages(failing: str | None = None) -> dict[str, httpx.Response]:
    pages = {}
    for n in (1, 2, 3):
        for kind, record in (("location", raw_location(f"L{n}")), ("tariff", raw_tariff(f"T{n}"))):
            url = f"{EXAMPLE}/site{n}/{kind}"
            pages[url] = (
                httpx.Response(500)
                if url == failing
                else httpx.Response(200, json=ocpi_body([record]), headers={"X-Total-Count": "1"})
            )
    return pages


def test_more_endpoints_reads_every_file_and_keeps_where_each_record_came_from():
    config = per_site_config()
    pages = per_site_pages()
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return serve_pages(pages)(request)

    with client_for(config, handler) as client:
        result = fetch(config, client, now=NOW)
    assert requested == [f"{EXAMPLE}/site{n}/location" for n in (1, 2, 3)] + [
        f"{EXAMPLE}/site{n}/tariff" for n in (1, 2, 3)
    ]
    assert result.complete
    locations = result.modules["locations"]
    assert locations.endpoint == f"{EXAMPLE}/site1/location"
    assert (len(locations.pages), len(locations.records), locations.total_reported) == (3, 3, 3)
    assert {
        loc.id.rsplit(":", 1)[1]: str(loc.provenance.source_url) for loc in result.locations
    } == {f"L{n}": f"{EXAMPLE}/site{n}/location" for n in (1, 2, 3)}
    assert {t.id.rsplit(":", 1)[1]: str(t.provenance.source_url) for t in result.tariffs} == {
        f"T{n}": f"{EXAMPLE}/site{n}/tariff" for n in (1, 2, 3)
    }


def test_one_failing_file_fails_the_fetch_and_says_how_far_it_got():
    config = per_site_config()
    pages = per_site_pages(failing=f"{EXAMPLE}/site2/tariff")
    with (
        client_for(config, serve_pages(pages)) as client,
        pytest.raises(FeedError, match="HTTP 500") as caught,
    ):
        fetch(config, client, now=NOW)
    modules = caught.value.modules
    assert modules["locations"].complete and len(modules["locations"].records) == 3
    assert not modules["tariffs"].complete and len(modules["tariffs"].records) == 1


def test_more_endpoints_join_the_host_checks():
    config = per_site_config(
        more_endpoints=[
            {
                "locations": {"url": "https://other.invalid/a/location", "status": "documented"},
                "tariffs": {"url": "https://other.invalid/a/tariff", "status": "documented"},
            }
        ]
    )
    assert operator_hosts(config) == {"example.invalid", "other.invalid"}
    assert "https://other.invalid/a/tariff" in config.feed_urls()


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"adapter": "custom"}, "more_endpoints only applies to the ocpi_221 adapter"),
        ({"endpoints": {}}, "more_endpoints needs locations and tariffs in endpoints"),
        (
            {"more_endpoints": [site_pair("site1")]},
            "is given more than once in endpoints and more_endpoints",
        ),
        (
            {"response_envelope": "by_module"},
            "more_endpoints cannot be used with response_envelope by_module",
        ),
    ],
    ids=["other-adapter", "no-endpoints", "repeated-url", "by-module"],
)
def test_more_endpoints_is_checked(overrides, message):
    with pytest.raises(ValidationError, match=message):
        per_site_config(**overrides)


# Politeness and retries


def test_requests_are_spaced_by_the_registry_delay():
    config = make_config(rate_limit={"min_seconds_between_requests": 7})
    sleeps = Recorder()
    with client_for(config, lambda r: httpx.Response(200, json=ocpi_body([])), sleeps) as client:
        client.get(f"{EXAMPLE}/a")
        client.get(f"{EXAMPLE}/b")
    assert sleeps.sleeps == [7]


def test_temporary_failures_are_retried_with_backoff_and_retry_after():
    config = make_config(rate_limit={"min_seconds_between_requests": 1})
    responses = iter(
        [
            httpx.Response(503),
            httpx.Response(429, headers={"Retry-After": "30"}),
            httpx.Response(200, json=ocpi_body([])),
        ]
    )
    sleeps = Recorder()
    with client_for(config, lambda r: next(responses), sleeps) as client:
        assert client.get(f"{EXAMPLE}/a").status_code == 200
    retry_waits = [s for s in sleeps.sleeps if s > 1]
    assert retry_waits == [5.0, 30.0]


def test_retries_give_up_with_a_clear_error():
    config = make_config()
    with (
        client_for(config, lambda r: httpx.Response(500)) as client,
        pytest.raises(FeedError, match="after 4 attempts: HTTP 500"),
    ):
        client.get(f"{EXAMPLE}/a")


def test_redirects_are_not_followed():
    config = make_config()
    redirect = httpx.Response(302, headers={"Location": "https://elsewhere.invalid/"})
    with client_for(config, lambda r: redirect) as client:
        assert client.get(f"{EXAMPLE}/a").status_code == 302


# Keys


def test_header_key_comes_from_the_environment(monkeypatch):
    config = make_config(
        auth={"method": "header", "name": "x-api-key", "secret_name": HEADER_ENV_NAME}
    )
    monkeypatch.setenv(HEADER_ENV_NAME, "test-value-123")
    seen = {}

    def handler(request):
        seen.update(request.headers)
        return httpx.Response(200, json=ocpi_body([]))

    with client_for(config, handler) as client:
        client.get(f"{EXAMPLE}/a")
    assert seen["x-api-key"] == "test-value-123"


def test_header_scheme_is_sent_before_the_key(monkeypatch):
    config = make_config(
        auth={
            "method": "header",
            "name": "Authorization",
            "scheme": "Token",
            "secret_name": HEADER_ENV_NAME,
        }
    )
    monkeypatch.setenv(HEADER_ENV_NAME, "test-value-789")
    seen = {}

    def handler(request):
        seen.update(request.headers)
        return httpx.Response(200, json=ocpi_body([]))

    with client_for(config, handler) as client:
        client.get(f"{EXAMPLE}/a")
    assert seen["authorization"] == "Token test-value-789"


def test_missing_key_names_the_secret_without_a_value(monkeypatch):
    config = make_config(
        auth={"method": "header", "name": "x-api-key", "secret_name": HEADER_ENV_NAME}
    )
    monkeypatch.delenv(HEADER_ENV_NAME, raising=False)
    with pytest.raises(FeedError, match="EXAMPLE_OPERATOR_TOKEN is not set"):
        client_for(config, lambda r: httpx.Response(200))


def test_query_param_key_is_sent_but_never_recorded(monkeypatch):
    config = make_config(
        auth={"method": "query_param", "name": "apiKey", "secret_name": PARAM_ENV_NAME}
    )
    monkeypatch.setenv(PARAM_ENV_NAME, "test-value-456")
    requested = []

    def handler(request):
        requested.append(str(request.url))
        return httpx.Response(500)

    with client_for(config, handler) as client, pytest.raises(FeedError) as error:
        client.get(f"{EXAMPLE}/locations")
    assert "apiKey=test-value-456" in requested[0]
    assert "test-value-456" not in str(error.value)

    pages = {f"{EXAMPLE}/locations?apiKey=test-value-456": httpx.Response(200, json=ocpi_body([]))}
    with client_for(config, serve_pages(pages)) as client:
        result = fetch_module(client, "locations", f"{EXAMPLE}/locations")
    assert result.pages[0].url == f"{EXAMPLE}/locations"  # the key is added only when sending


def test_an_echoed_key_is_removed_from_saved_pages_issues_and_errors(monkeypatch, tmp_path):
    config = make_config(
        auth={"method": "query_param", "name": "apiKey", "secret_name": PARAM_ENV_NAME},
        licence={"name": "OGL-3.0", "basis": "test", "checked": "2026-10-07"},
    )
    echoed = "test-value/echo+1"  # has characters that change when URL-encoded
    monkeypatch.setenv(PARAM_ENV_NAME, echoed)
    encoded = "test-value%2Fecho%2B1"
    echo = f"{EXAMPLE}/locations?apiKey={encoded}&offset=1"
    location = raw_location("A", address=f"Key {echoed} here")

    def handler(request):
        if request.url.path.endswith("/tariffs"):
            return httpx.Response(200, json=ocpi_body([]))
        if request.url.params.get("offset"):
            body = ocpi_body([]) | {"status_code": 2001, "status_message": f"bad key {echoed}"}
            return httpx.Response(200, json=body)
        return httpx.Response(
            200,
            json=ocpi_body([location, {"id": echoed, "publish": True}]),
            headers={"Link": f'<{echo}>; rel="next"', "X-Total-Count": "3"},
        )

    with client_for(config, handler) as client, pytest.raises(FeedError) as error:
        fetch(config, client, now=NOW)
    assert echoed not in str(error.value) and "bad key REDACTED" in str(error.value)

    with client_for(config, handler) as client:
        result = fetch(config, client, now=NOW, max_pages=1)
    run.save_raw(result, tmp_path)
    saved = (tmp_path / "locations_page1.json").read_text()
    assert "REDACTED" in saved
    assert echoed not in saved and encoded not in saved
    assert not [issue for issue in result.issues if echoed in issue]
    assert [issue for issue in result.issues if "location 'REDACTED' skipped" in issue]
    assert result.locations[0].address.street == "Key REDACTED here"


def test_a_key_is_never_sent_over_plain_http(monkeypatch):
    config = make_config(
        auth={"method": "header", "name": "x-api-key", "secret_name": HEADER_ENV_NAME}
    )
    monkeypatch.setenv(HEADER_ENV_NAME, "test-value-321")
    sent = []
    with (
        client_for(config, lambda r: sent.append(r) or httpx.Response(200)) as client,
        pytest.raises(FeedError, match="not sending a key over plain http"),
    ):
        client.get("http://example.invalid/ocpi/locations")
    assert sent == []


def test_basic_auth_sends_the_username_and_password_from_the_environment(monkeypatch):
    config = make_config(auth=BASIC_AUTH)
    monkeypatch.setenv(USERNAME_ENV_NAME, "someone@example.invalid")
    monkeypatch.setenv(PASSWORD_ENV_NAME, "test-pass:word")
    seen = {}

    def handler(request):
        seen.update(request.headers)
        return httpx.Response(200, json=ocpi_body([]))

    with client_for(config, handler) as client:
        client.get(f"{EXAMPLE}/a")
    # RFC 7617: base64 of "username:password"; a colon in the password is kept as sent.
    expected = base64.b64encode(b"someone@example.invalid:test-pass:word").decode()
    assert seen["authorization"] == f"Basic {expected}"


@pytest.mark.parametrize("missing", [USERNAME_ENV_NAME, PASSWORD_ENV_NAME])
def test_basic_auth_names_a_missing_secret_without_a_value(monkeypatch, missing):
    config = make_config(auth=BASIC_AUTH)
    monkeypatch.setenv(USERNAME_ENV_NAME, "someone@example.invalid")
    monkeypatch.setenv(PASSWORD_ENV_NAME, "test-pass-1")
    monkeypatch.delenv(missing)
    with pytest.raises(FeedError, match=f"{missing} is not set") as error:
        client_for(config, lambda r: httpx.Response(200))
    assert "someone@example.invalid" not in str(error.value)
    assert "test-pass-1" not in str(error.value)


def test_basic_auth_username_password_and_header_are_removed_from_anything_shown(monkeypatch):
    config = make_config(auth=BASIC_AUTH)
    monkeypatch.setenv(USERNAME_ENV_NAME, "someone@example.invalid")
    monkeypatch.setenv(PASSWORD_ENV_NAME, "test-pass-2")
    encoded = base64.b64encode(b"someone@example.invalid:test-pass-2").decode()

    def handler(request):
        body = {"status_code": 2001, "status_message": f"bad {request.headers['authorization']}"}
        return httpx.Response(200, json=body)

    with client_for(config, handler) as client:
        echoed = client.redact(client.get(f"{EXAMPLE}/a").json())
        shown = client.redact("user someone@example.invalid, password test-pass-2")
    assert echoed["status_message"] == "bad Basic REDACTED"
    assert encoded not in str(echoed)
    assert shown == "user REDACTED, password REDACTED"


def test_basic_auth_is_never_sent_over_plain_http(monkeypatch):
    config = make_config(auth=BASIC_AUTH)
    monkeypatch.setenv(USERNAME_ENV_NAME, "someone@example.invalid")
    monkeypatch.setenv(PASSWORD_ENV_NAME, "test-pass-3")
    sent = []
    with (
        client_for(config, lambda r: sent.append(r) or httpx.Response(200)) as client,
        pytest.raises(FeedError, match="not sending a key over plain http"),
    ):
        client.get("http://example.invalid/ocpi/locations")
    assert sent == []


# Converting records


def run_with_locations(records: list[dict]):
    config = make_config(licence={"name": "OGL-3.0", "basis": "test", "checked": "2026-10-07"})
    pages = {
        f"{EXAMPLE}/locations": httpx.Response(200, json=ocpi_body(records)),
        f"{EXAMPLE}/tariffs": httpx.Response(200, json=ocpi_body([])),
    }
    with client_for(config, serve_pages(pages)) as client:
        return fetch(config, client, now=NOW)


def test_locations_not_allowed_to_be_published_are_never_kept():
    result = run_with_locations(
        [raw_location("A"), raw_location("B", publish=False), raw_location("C", publish=None)]
    )
    assert [loc.id for loc in result.locations] == ["example_operator:GB:EXA:A"]
    assert "location not kept: publish is false" in result.issues
    assert "location not kept: publish flag missing" in result.issues


def test_a_broken_record_is_skipped_and_the_rest_kept():
    broken = raw_location("BAD")
    del broken["coordinates"]
    result = run_with_locations([broken, raw_location("GOOD")])
    assert [loc.id.rsplit(":", 1)[1] for loc in result.locations] == ["GOOD"]
    assert "location 'BAD' skipped: missing field 'coordinates'" in result.issues


def test_duplicate_records_keep_the_last_copy():
    result = run_with_locations([raw_location("A", name="old"), raw_location("A", name="new")])
    assert [loc.name for loc in result.locations] == ["new"]
    assert "duplicate location record; kept the last copy" in result.issues


def _place(uid: str, latitude: str, name: str) -> dict:
    raw = raw_location("5010", name=name)
    raw["coordinates"] = {"latitude": latitude, "longitude": "-0.52417"}
    raw["evses"][0]["uid"] = uid
    return raw


def test_two_places_with_one_id_are_both_kept_in_any_order():
    # Shell Recharge's feed on 24 December 2026, for 49 ids.
    hub, lamp_post = _place("712d2e54-1", "52.392622", "Hub"), _place("5225", "53.389834", "Post")
    for records in ([hub, lamp_post], [lamp_post, hub]):
        result = run_with_locations(records)
        assert {loc.id: loc.name for loc in result.locations} == {
            "example_operator:GB:EXA:5010": "Post",
            "example_operator:GB:EXA:5010#evse=712d2e54-1": "Hub",
        }
        assert result.issues == ["location id also used for another place; both kept"]


@pytest.mark.parametrize(
    "second",
    [
        _place("5225", "52.392622", "moved, with the same EVSE"),
        _place("9999", "53.389834", "at the same point, with a new EVSE"),
        _place("5225", "52.392622", "with no EVSEs") | {"evses": []},
    ],
    ids=lambda raw: raw["name"],
)
def test_a_repeat_that_may_be_the_same_place_still_replaces_the_first(second):
    result = run_with_locations([_place("5225", "53.389834", "first"), second])
    assert [loc.name for loc in result.locations] == [second["name"]]
    assert "duplicate location record; kept the last copy" in result.issues


def test_a_withheld_place_does_not_withdraw_the_other_with_its_id():
    hub, lamp_post = _place("712d2e54-1", "52.392622", "Hub"), _place("5225", "53.389834", "Post")
    result = run_with_locations([hub | {"publish": False}, lamp_post])
    assert [loc.name for loc in result.locations] == ["Post"]
    assert result.dropped_location_ids == ["example_operator:GB:EXA:5010#evse=712d2e54-1"]


def test_three_phase_power_and_stated_power():
    issues = IssueLog()
    config = make_config()
    location = location_from_ocpi(
        raw_location(), config, source_url=EXAMPLE, fetched_at=NOW, issues=issues
    )
    assert location.evses[0].connectors[0].max_kw == 22.08  # 230 V x 32 A x 3 phases

    stated = raw_location()
    stated["evses"][0]["connectors"][0]["max_electric_power"] = 11000
    location = location_from_ocpi(stated, config, source_url=EXAMPLE, fetched_at=NOW, issues=issues)
    assert location.evses[0].connectors[0].max_kw == 11.0


def test_two_phase_power_is_not_guessed():
    issues = IssueLog()
    raw = raw_location()
    raw["evses"][0]["connectors"][0]["power_type"] = "AC_2_PHASE"
    location = location_from_ocpi(
        raw, make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=issues
    )
    assert location.evses[0].connectors[0].max_kw is None
    assert issues.lines() == ["connector power not calculated for power_type 'ac_2_phase'"]


VOLTAGE_DECISION = {
    "decided": "2026-10-30",
    "basis": "The feed gives 400 V between lines.",
    "evidence_url": "https://example.invalid/findings",
    "published_volts": 400,
    "read_as_volts": 230,
}


def _power(connector: dict, decision: dict | None) -> tuple[object, IssueLog]:
    issues = IssueLog()
    raw = raw_location()
    raw["evses"][0]["connectors"][0].update(connector)
    config = make_config(line_to_line_voltage=decision) if decision else make_config()
    location = location_from_ocpi(raw, config, source_url=EXAMPLE, fetched_at=NOW, issues=issues)
    return location.evses[0].connectors[0], issues


def test_a_line_to_line_voltage_is_read_only_as_the_owner_decided():
    one_phase = {"power_type": "AC_1_PHASE", "max_voltage": 400, "max_amperage": 32}
    connector, issues = _power(one_phase, None)
    assert (connector.max_kw, connector.max_kw_note) == (12.8, None), "as published without it"
    assert issues.lines() == []

    connector, issues = _power(one_phase, VOLTAGE_DECISION)
    assert connector.max_kw == 7.36
    assert connector.max_kw_note == (
        "Worked out by this project at 230 V: the feed gives 400 V, which UK supplies do not "
        "give between one phase and neutral."
    )
    assert issues.lines() == [
        "connector max_voltage 400 V on ac_1_phase; power worked out at 230 V under the "
        "decision recorded in the operator file"
    ]
    three = {"power_type": "AC_3_PHASE", "max_voltage": 400, "max_amperage": 32}
    assert _power(three, VOLTAGE_DECISION)[0].max_kw == 22.08


@pytest.mark.parametrize(
    "connector",
    [
        # A stated power is used as it is.
        {
            "power_type": "AC_1_PHASE",
            "max_voltage": 400,
            "max_amperage": 32,
            "max_electric_power": 7400,
        },
        # DC at 400 V is normal.
        {"power_type": "DC", "max_voltage": 400, "max_amperage": 125},
        # Only the exact voltage named.
        {"power_type": "AC_1_PHASE", "max_voltage": 260, "max_amperage": 32},
        {"power_type": "AC_3_PHASE", "max_voltage": 230, "max_amperage": 32},
    ],
)
def test_the_voltage_decision_touches_nothing_else(connector):
    with_decision, _ = _power(connector, VOLTAGE_DECISION)
    without, _ = _power(connector, None)
    assert with_decision.max_kw == without.max_kw
    assert with_decision.max_kw_note is None


def test_the_voltage_decision_must_read_a_lower_voltage():
    with pytest.raises(ValidationError):
        make_config(line_to_line_voltage={**VOLTAGE_DECISION, "read_as_volts": 400})


PHASES_DECISION = {
    "decided": "2026-12-01",
    "basis": "Test.",
    "evidence_url": EXAMPLE,
    "published_power_types": ["POWER_TYPE_ENUM_AC"],
    "power_type": "ac_1_phase",
}


def _phases(connector: dict, decision: dict | None) -> tuple[object, IssueLog]:
    issues = IssueLog()
    raw = raw_location()
    raw["evses"][0]["connectors"][0].update(connector)
    config = make_config(assumed_ac_phases=decision) if decision else make_config()
    location = location_from_ocpi(raw, config, source_url=EXAMPLE, fetched_at=NOW, issues=issues)
    return location.evses[0].connectors[0], issues


def test_ac_with_no_phases_is_read_only_as_the_owner_decided():
    ac = {"power_type": "POWER_TYPE_ENUM_AC", "max_voltage": 230, "max_amperage": 32}
    connector, _ = _phases(ac, None)
    assert (connector.power_type, connector.max_kw, connector.max_kw_note) == (
        "unknown",
        None,
        None,
    )
    connector, issues = _phases(ac, PHASES_DECISION)
    assert (connector.power_type, connector.max_kw) == ("ac_1_phase", 7.36)
    assert connector.max_kw_note == (
        "Worked out by this project as single phase: the feed says AC but gives no number of "
        "phases or power."
    )
    assert issues.lines() == [
        "connector power_type 'POWER_TYPE_ENUM_AC' gives no number of phases; shown as "
        "ac_1_phase under the decision recorded in the operator file"
    ]
    three = {**PHASES_DECISION, "power_type": "ac_3_phase"}
    assert _phases({**ac, "max_amperage": 16}, three)[0].max_kw == 11.04
    # A stated power is used as it is, with no note.
    stated, _ = _phases({**ac, "max_electric_power": 7000}, PHASES_DECISION)
    assert (stated.power_type, stated.max_kw, stated.max_kw_note) == ("ac_1_phase", 7.0, None)


@pytest.mark.parametrize(
    "connector",
    [
        {"power_type": "AC_3_PHASE", "max_voltage": 230, "max_amperage": 32},
        {"power_type": "DC", "max_voltage": 400, "max_amperage": 125},
        {"power_type": "AC", "max_voltage": 230, "max_amperage": 32},
    ],
)
def test_the_phases_decision_touches_nothing_else(connector):
    with_decision, _ = _phases(connector, PHASES_DECISION)
    without, _ = _phases(connector, None)
    assert (with_decision.power_type, with_decision.max_kw) == (
        without.power_type,
        without.max_kw,
    )
    assert with_decision.max_kw_note is None


def test_the_phases_decision_never_names_an_ocpi_power_type():
    with pytest.raises(ValidationError, match=r"OCPI 2\.2\.1 power type"):
        make_config(assumed_ac_phases={**PHASES_DECISION, "published_power_types": ["ac_1_phase"]})


def test_values_that_are_not_ocpi_become_unknown():
    issues = IssueLog()
    raw = raw_location(country="GB", opening_times={"twentyfourseven": False})
    raw["evses"][0]["status"] = "WORKING"
    location = location_from_ocpi(
        raw, make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=issues
    )
    assert location.address.country is None
    assert location.opening_hours is None
    assert location.evses[0].status == "unknown"
    assert len(issues.lines()) == 3


def test_ids_sent_as_numbers_are_read_as_their_digits():
    # info.smartcharging.uk sends location and connector ids as JSON numbers (2026-10-10).
    issues = IssueLog()
    raw = raw_location(95471)
    raw["evses"][0]["connectors"][0]["id"] = 1
    location = location_from_ocpi(
        raw, make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=issues
    )
    assert location.id == "example_operator:GB:EXA:95471"
    assert location.evses[0].connectors[0].id == "1"
    assert issues.lines() == [
        "connector id is a number, not a string; read as its digits",
        "location id is a number, not a string; read as its digits",
    ]


def test_an_id_that_is_true_or_false_is_still_refused():
    raw = raw_location()
    raw["evses"][0]["connectors"][0]["id"] = True
    with pytest.raises(ValidationError):
        location_from_ocpi(
            raw, make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=IssueLog()
        )


def test_timestamps_without_a_zone_are_utc():
    assert parse_ocpi_datetime("2026-10-07T10:00:00") == datetime(2026, 10, 7, 10, tzinfo=UTC)
    assert parse_ocpi_datetime("2026-10-07T10:00:00Z") == datetime(2026, 10, 7, 10, tzinfo=UTC)
    assert parse_ocpi_datetime(None) is None


# The command line


def test_fixtures_mode_runs_offline(capsys):
    assert run.main(["--fixtures"]) == 0
    assert "chargy: fetched" in capsys.readouterr().out


def test_live_mode_refuses_operators_that_are_not_enabled(capsys):
    assert run.main(["--live", "gridserve"]) == 1
    assert "not enabled" in capsys.readouterr().err


def test_live_mode_rejects_unknown_operators(capsys):
    assert run.main(["--live", "nobody"]) == 1
    assert "no operator 'nobody'" in capsys.readouterr().err


def test_a_failed_live_run_writes_a_failure_log(tmp_path, monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise FeedError("gave up on https://char.gy/open-ocpi/locations: HTTP 503")

    monkeypatch.setattr(run, "run_operator", fail)
    assert run.main(["--live", "chargy", "--log-dir", str(tmp_path)]) == 1
    log = json.loads((tmp_path / "chargy.json").read_text())
    assert log["failed"] is True and log["complete"] is False
    assert log["issues"] == ["Run failed: gave up on https://char.gy/open-ocpi/locations: HTTP 503"]
    assert "HTTP 503" in capsys.readouterr().err


def test_live_all_fetches_every_enabled_operator_in_turn(tmp_path, monkeypatch):
    fetched = []

    def fake(config, **kwargs):
        fetched.append(config.id)
        raise FeedError(f"{config.id}: stopped by the test")

    monkeypatch.setattr(run, "run_operator", fake)
    assert run.main(["--live", "all", "--log-dir", str(tmp_path)]) == 1
    enabled = sorted(i for i, c in load_registry().items() if c.enabled)
    # Operators on different hosts are fetched at the same time, so only the set is fixed.
    assert sorted(fetched) == enabled
    assert sorted(p.stem for p in tmp_path.glob("*.json")) == enabled


def test_live_all_publishes_the_rest_when_one_operator_fails(tmp_path, monkeypatch, capsys):
    replayed = {r.operator_id: r for r in run.run_fixtures(load_registry())}

    def fake(config, **kwargs):
        if config.id == "jolt":
            raise FeedError("gave up on the Jolt feed: HTTP 503")
        return replayed[config.id]

    monkeypatch.setattr(run, "run_operator", fake)
    logs, out = tmp_path / "logs", tmp_path / "build"
    code = run.main(["--live", "all", "--log-dir", str(logs), "--publish", str(out)])
    assert code == run.EXIT_SOME_FAILED
    assert json.loads((logs / "jolt.json").read_text())["failed"] is True
    manifest = json.loads((out / "data" / "manifest.json").read_text())
    assert "jolt" not in manifest["operators"]
    assert set(manifest["operators"]) == set(replayed) - {"jolt"}
    assert "left out: jolt" in capsys.readouterr().err


def test_charge_point_labels_and_parking_restrictions_are_kept():
    issues = IssueLog()
    raw = raw_location()
    raw["evses"][0].update(
        physical_reference=" Bay 3 ",
        parking_restrictions=["CUSTOMERS", "EV_ONLY", "CUSTOMERS", "TAXI_ONLY"],
    )
    raw["evses"].append({**raw["evses"][0], "uid": "E2", "physical_reference": 12})
    raw["evses"].append({**raw["evses"][0], "uid": "E3", "physical_reference": ""})
    raw["evses"][2].pop("parking_restrictions")
    location = location_from_ocpi(
        raw, make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=issues
    )
    first, second, third = location.evses
    assert first.physical_reference == "Bay 3"
    # In the order sent, each once; a value outside OCPI 2.2.1 is ignored and logged.
    assert first.parking_restrictions == ["customers", "ev_only"]
    assert second.physical_reference == "12"
    assert third.physical_reference is None
    assert third.parking_restrictions == []
    assert issues.lines() == [
        "EVSE parking restriction 'TAXI_ONLY' is not an OCPI 2.2.1 value; ignored (2 times)"
    ]


def test_parking_restrictions_sent_as_one_string_are_read_as_a_list():
    issues = IssueLog()
    raw = raw_location()
    raw["evses"][0]["parking_restrictions"] = "ev_only, plugged,,ev_only,bus_only"
    raw["evses"].append({**raw["evses"][0], "uid": "E2", "parking_restrictions": "customers"})
    raw["evses"].append({**raw["evses"][0], "uid": "E3", "parking_restrictions": ""})
    raw["evses"].append({**raw["evses"][0], "uid": "E4", "parking_restrictions": 3})
    location = location_from_ocpi(
        raw, make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=issues
    )
    first, second, third, fourth = location.evses
    assert first.parking_restrictions == ["ev_only", "plugged"]
    assert second.parking_restrictions == ["customers"]
    assert third.parking_restrictions == fourth.parking_restrictions == []
    assert issues.lines() == [
        "EVSE parking restriction 'BUS_ONLY' is not an OCPI 2.2.1 value; ignored",
        "EVSE parking_restrictions is not a list; ignored",
        "EVSE parking_restrictions is one string, not a list; read as a list (2 times)",
    ]


def test_directions_are_kept_as_the_operators_english_text():
    issues = IssueLog()
    raw = raw_location()
    raw["directions"] = [
        {"language": "cy", "text": "Yn y maes parcio"},
        {"language": "en", "text": "  Car Park Opening Times: 07:00 - 19:00\n"},
    ]
    raw["evses"][0]["directions"] = [{"language": "en", "text": "Disabled Parking Bay"}]
    for uid, directions in (
        ("E2", [{"language": "en", "text": " "}]),
        ("E3", "Behind the barrier"),
        ("E4", [{"language": "fr", "text": "Ici"}]),
        ("E5", ["Behind the barrier"]),
    ):
        raw["evses"].append({**raw["evses"][0], "uid": uid, "directions": directions})
    location = location_from_ocpi(
        raw, make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=issues
    )
    assert location.directions == "Car Park Opening Times: 07:00 - 19:00"
    assert [e.directions for e in location.evses] == [
        "Disabled Parking Bay",
        None,
        None,
        "Ici",
        None,
    ]
    assert issues.lines() == ["EVSE directions is not a list of DisplayText; ignored (2 times)"]
    raw.pop("directions")
    assert (
        location_from_ocpi(
            raw, make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=IssueLog()
        ).directions
        is None
    )


def test_directions_sent_as_one_displaytext_object_are_read_as_a_list_of_one():
    # Monta's shape: one object, with the country code "gb" as its language (ADR 0030).
    issues = IssueLog()
    raw = raw_location()
    raw["directions"] = {"language": "gb", "text": " Chargers at the rear of the car park\n"}
    raw["evses"][0]["directions"] = {"language": "gb", "text": "Bay 3"}
    raw["evses"].append({**raw["evses"][0], "uid": "E2", "directions": {"language": "gb"}})
    location = location_from_ocpi(
        raw, make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=issues
    )
    assert location.directions == "Chargers at the rear of the car park"
    assert [e.directions for e in location.evses] == ["Bay 3", None]
    assert issues.lines() == [
        "EVSE directions is one DisplayText object, not a list; read as a list of one (2 times)",
        "location directions is one DisplayText object, not a list; read as a list of one",
    ]


def test_capabilities_are_kept_once_each_and_other_values_logged():
    issues = IssueLog()
    raw = raw_location()
    raw["evses"][0]["capabilities"] = [
        "REMOTE_START_STOP_CAPABLE",
        "CONTACTLESS_CARD_SUPPORT",
        "REMOTE_START_STOP_CAPABLE",
        "",
        "contactless_card_support",
    ]
    raw["evses"].append({**raw["evses"][0], "uid": "E2", "capabilities": "RFID_READER"})
    location = location_from_ocpi(
        raw, make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=issues
    )
    first, second = location.evses
    assert first.capabilities == ["remote_start_stop_capable", "contactless_card_support"]
    assert second.capabilities == []
    assert issues.lines() == [
        "EVSE capabilities is not a list; ignored",
        "EVSE capability '' is not an OCPI 2.2.1 value; ignored",
        "EVSE capability 'contactless_card_support' is not an OCPI 2.2.1 value; ignored",
    ]


def test_parking_type_is_kept_and_other_values_are_unknown():
    issues = IssueLog()
    raw = raw_location()
    raw["parking_type"] = "ALONG_MOTORWAY"
    convert = partial(
        location_from_ocpi, config=make_config(), source_url=EXAMPLE, fetched_at=NOW, issues=issues
    )
    assert convert(raw).parking_type == "along_motorway"
    assert convert({**raw, "parking_type": "UNKNOWN"}).parking_type is None
    assert convert({**raw, "parking_type": None}).parking_type is None
    assert issues.lines() == [
        "location parking_type 'UNKNOWN' is not an OCPI 2.2.1 value; recorded as unknown"
    ]


SOCKET_TYPES = {
    "decided": "2026-10-30",
    "basis": "Common names of OCPI plug types.",
    "evidence_url": "https://example.invalid/locations",
    "types": {"Type 2": "IEC_62196_T2"},
}
FROM_CONNECTORS = {
    "decided": "2026-10-30",
    "basis": "Connectors give OCPI statuses.",
    "evidence_url": "https://example.invalid/locations",
}


def test_socket_type_is_read_only_as_the_owner_decided_and_never_over_a_standard():
    raw = raw_location()
    connector = raw["evses"][0]["connectors"][0]
    del connector["standard"]
    connector["socket_type"] = "Type 2"
    convert = partial(location_from_ocpi, source_url=EXAMPLE, fetched_at=NOW, issues=IssueLog())
    assert convert(raw, make_config()).evses[0].connectors[0].standard == "unknown"
    decided = make_config(socket_types=SOCKET_TYPES)
    assert convert(raw, decided).evses[0].connectors[0].standard == "IEC_62196_T2"
    connector["socket_type"] = "Type 3"
    assert convert(raw, decided).evses[0].connectors[0].standard == "unknown"
    connector.update(standard="CHADEMO", socket_type="Type 2")
    assert convert(raw, decided).evses[0].connectors[0].standard == "CHADEMO"
    with pytest.raises(ValidationError, match=r"not an OCPI 2\.2\.1 ConnectorType"):
        make_config(socket_types={**SOCKET_TYPES, "types": {"Type 2": "TYPE_2"}})


@pytest.mark.parametrize(
    ("connector_statuses", "shown"),
    [
        (["Available", "AVAILABLE"], "available"),
        (["Charging"], "charging"),
        (["Available", "Charging"], "unknown"),
        (["Unavailable"], "unknown"),
        ([None], "unknown"),
    ],
)
def test_status_comes_from_connectors_only_where_they_all_give_one_ocpi_status(
    connector_statuses, shown
):
    raw = raw_location()
    evse = raw["evses"][0]
    evse["status"] = "idle"
    evse["connectors"] = [
        {**evse["connectors"][0], "id": str(n), "status": status}
        for n, status in enumerate(connector_statuses, start=1)
    ]
    convert = partial(location_from_ocpi, source_url=EXAMPLE, fetched_at=NOW, issues=IssueLog())
    assert convert(raw, make_config()).evses[0].status == "unknown"
    decided = make_config(status_from_connectors=FROM_CONNECTORS)
    assert convert(raw, decided).evses[0].status == shown


def test_an_ocpi_evse_status_is_never_replaced_by_its_connectors():
    raw = raw_location()
    raw["evses"][0]["connectors"][0]["status"] = "Charging"
    config = make_config(status_from_connectors=FROM_CONNECTORS)
    location = location_from_ocpi(
        raw, config, source_url=EXAMPLE, fetched_at=NOW, issues=IssueLog()
    )
    assert location.evses[0].status == "available"


def test_floor_level_is_kept_as_published_unless_the_owner_decided_not_to_read_it():
    issues = IssueLog()
    raw = raw_location()
    raw["evses"][0]["floor_level"] = " -2 "
    convert = partial(location_from_ocpi, source_url=EXAMPLE, fetched_at=NOW, issues=issues)
    assert convert(raw, make_config()).evses[0].floor_level == "-2"
    for value in (None, "", "  "):
        raw["evses"][0]["floor_level"] = value
        assert convert(raw, make_config()).evses[0].floor_level is None
    raw["evses"][0]["floor_level"] = 2
    assert convert(raw, make_config()).evses[0].floor_level is None
    assert issues.lines() == ["EVSE floor_level is not a string; ignored"]

    decision = {
        "decided": "2026-10-30",
        "basis": "The values are the start of each location's name.",
        "evidence_url": "https://example.invalid/locations",
    }
    issues = IssueLog()
    raw["evses"][0]["floor_level"] = "MFG "
    location = location_from_ocpi(
        raw,
        make_config(floor_level_not_read=decision),
        source_url=EXAMPLE,
        fetched_at=NOW,
        issues=issues,
    )
    assert location.evses[0].floor_level is None
    assert issues.lines() == [
        "EVSE floor_level not read, under the decision recorded in the operator file"
    ]


def test_a_nonstandard_parking_restriction_is_read_only_as_the_owner_decided():
    decision = {
        "decided": "2026-10-12",
        "basis": "Read as taxis only.",
        "evidence_url": "https://example.invalid/locations",
        "restrictions": {"TAXI_ONLY": "taxis_only"},
    }
    issues = IssueLog()
    raw = raw_location()
    raw["evses"][0]["parking_restrictions"] = ["TAXI_ONLY", "BUS_ONLY"]
    location = location_from_ocpi(
        raw,
        make_config(nonstandard_parking_restrictions=decision),
        source_url=EXAMPLE,
        fetched_at=NOW,
        issues=issues,
    )
    assert location.evses[0].parking_restrictions == ["taxis_only"]
    assert issues.lines() == [
        "EVSE parking restriction 'BUS_ONLY' is not an OCPI 2.2.1 value; ignored",
        "EVSE parking restriction 'TAXI_ONLY' is not an OCPI 2.2.1 value; read as taxis_only "
        "under the decision recorded in the operator file",
    ]
    for value, reading in (("CUSTOMERS", "taxis_only"), ("BUS_ONLY", "available")):
        with pytest.raises(ValidationError):
            make_config(
                nonstandard_parking_restrictions={**decision, "restrictions": {value: reading}}
            )

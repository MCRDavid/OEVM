"""Reading an operator through the OCPI handshake Worker (adapters/http.py, ADR 0025).

No test touches the network: requests go to httpx.MockTransport. Every token and address
here is made up.
"""

import base64
import uuid

import httpx
import pytest

from adapters import http
from adapters.http import (
    HANDOUT_PATH,
    PULL_TOKEN_HEADER,
    FeedError,
    PoliteClient,
    credentials_for,
    operator_hosts,
)
from pipeline import run
from pipeline.registry import load_registry
from schema.operator import OperatorConfig

WORKER = "https://oevm-ocpi.example.workers.dev"
PULL = "test-pull-token-not-real-0123456789abcdef"
TOKEN_B = "test-operator-token-not-real-0123456789"
LOCATIONS = "https://cpo.example.com/ocpi/cpo/2.2.1/locations"
TARIFFS = "https://cpo.example.com/ocpi/cpo/2.2.1/tariffs"


def handshake_config(**changes) -> OperatorConfig:
    """Tesla's operator file as if read through the Worker: a test copy, not the file."""
    data = load_registry()["tesla"].model_dump(mode="json")
    data.update(
        adapter="ocpi_221",
        auth={
            "method": "ocpi_handshake",
            "name": "Authorization",
            "scheme": "Token",
            "secret_name": "OCPI_PULL_TOKEN",  # pragma: allowlist secret
        },
        ocpi_handshake={
            "decided": "2026-12-01",
            "basis": "The operator offers its data only through an OCPI credentials handshake.",
            "evidence_url": "https://developer.tesla.com/en_GB/docs/charging/roaming",
            "url_variable": "OCPI_WORKER_URL",
        },
    )
    data.update(changes)
    return OperatorConfig.model_validate(data)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("OCPI_WORKER_URL", WORKER)
    monkeypatch.setenv("OCPI_PULL_TOKEN", PULL)


def handout(**changes) -> dict:
    body = {
        "state": "registered",
        "token": TOKEN_B,
        "token_encoding": "base64",
        "version": "2.2.1",
        "locations_url": LOCATIONS,
        "tariffs_url": TARIFFS,
        "handouts": {"count": 1, "last_at": "2026-12-01T09:57:03.797Z"},
    }
    body.update(changes)
    return body


def ocpi(data: list) -> dict:
    return {"data": data, "status_code": 1000, "timestamp": "2026-12-01T10:00:00Z"}


def server(worker_status: int = 200, worker_body: dict | None = None):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url) == WORKER + HANDOUT_PATH:
            return httpx.Response(worker_status, json=worker_body or handout())
        return httpx.Response(200, json=ocpi([]))

    return seen, httpx.MockTransport(handler)


def test_the_schema_ties_the_auth_method_to_the_owners_decision():
    assert handshake_config().ocpi_handshake.url_variable == "OCPI_WORKER_URL"
    with pytest.raises(ValueError, match="go together"):
        handshake_config(ocpi_handshake=None)
    with pytest.raises(ValueError, match="must differ"):
        handshake_config(
            ocpi_handshake={
                "decided": "2026-12-01",
                "basis": "Read through a handshake.",
                "evidence_url": "https://developer.tesla.com/en_GB/docs/charging/roaming",
                "url_variable": "OCPI_PULL_TOKEN",
            }
        )


def test_the_addresses_are_never_fixed_in_the_file():
    with pytest.raises(ValueError, match="no base_url, endpoints"):
        handshake_config(base_url="https://cpo.example.com/ocpi/cpo/2.2.1")
    with pytest.raises(ValueError, match="no base_url, endpoints"):
        handshake_config(endpoints={"locations": {"url": LOCATIONS, "status": "documented"}})
    with pytest.raises(ValueError, match="uses the ocpi_221 adapter"):
        handshake_config(adapter="custom")


def test_the_pull_token_is_never_sent_to_the_operator(env):
    config = handshake_config()
    assert credentials_for(config) == ({}, {})
    seen, transport = server()
    with PoliteClient(config, transport=transport, sleep=lambda _: None) as client:
        client.connect_handshake(config)
        client.get(LOCATIONS)
    worker, operator = seen
    assert worker.headers[PULL_TOKEN_HEADER] == PULL
    assert "Authorization" not in worker.headers
    assert PULL_TOKEN_HEADER not in operator.headers
    assert PULL not in str(operator.headers)


def test_the_operator_gets_its_own_token_base64_encoded_with_request_ids(env):
    config = handshake_config()
    seen, transport = server()
    with PoliteClient(config, transport=transport, sleep=lambda _: None) as client:
        connected = client.connect_handshake(config)
        client.get(LOCATIONS)
        client.get(LOCATIONS)
    encoded = base64.b64encode(TOKEN_B.encode()).decode()
    first, second = seen[1], seen[2]
    assert first.headers["Authorization"] == f"Token {encoded}"
    assert first.headers["User-Agent"] == http.USER_AGENT
    uuid.UUID(first.headers["X-Request-ID"])
    assert first.headers["X-Correlation-ID"] == first.headers["X-Request-ID"]
    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]
    # No request IDs to the Worker, which records whether the operator sends them.
    assert "X-Request-ID" not in seen[0].headers
    assert connected.endpoints["locations"].url == LOCATIONS
    assert connected.endpoints["tariffs"].url == TARIFFS
    assert config.endpoints == {}  # the file's copy is unchanged


def test_a_token_the_handshake_found_plain_is_sent_plain(env):
    config = handshake_config()
    seen, transport = server(worker_body=handout(token_encoding="plain"))
    with PoliteClient(config, transport=transport, sleep=lambda _: None) as client:
        client.connect_handshake(config)
        client.get(LOCATIONS)
    assert seen[1].headers["Authorization"] == f"Token {TOKEN_B}"


def test_every_token_form_and_the_workers_address_are_redacted(env):
    config = handshake_config()
    _seen, transport = server()
    encoded = base64.b64encode(TOKEN_B.encode()).decode()
    with PoliteClient(config, transport=transport, sleep=lambda _: None) as client:
        client.connect_handshake(config)
        text = f"{TOKEN_B} {encoded} {PULL} {WORKER}/x oevm-ocpi.example.workers.dev"
        cleaned = client.redact(text)
    assert TOKEN_B not in cleaned
    assert encoded not in cleaned
    assert PULL not in cleaned
    assert "workers.dev" not in cleaned


@pytest.mark.parametrize(
    ("status", "body", "problem"),
    [
        (200, handout(state="unregistered"), "connection is unregistered"),
        (200, handout(state="ended"), "connection is ended"),
        (200, handout(token=""), "no token"),
        (200, handout(token_encoding=None), "no usable token form"),
        (200, handout(locations_url="http://cpo.example.com/locations"), "no https locations_url"),
        (200, handout(tariffs_url=None), "no https tariffs_url"),
        (403, {"error": "Not allowed."}, "refused the pull token"),
        (409, {"state": "handshake_in_progress"}, "part-way through a handshake"),
    ],
)
def test_no_usable_handout_stops_the_operator(env, status, body, problem):
    config = handshake_config()
    seen, transport = server(worker_status=status, worker_body=body)
    with (
        PoliteClient(config, transport=transport, sleep=lambda _: None) as client,
        pytest.raises(FeedError, match=problem) as caught,
    ):
        client.connect_handshake(config)
    assert len(seen) == 1
    assert TOKEN_B not in str(caught.value)
    assert "workers.dev" not in str(caught.value)


@pytest.mark.parametrize(
    ("url", "problem"),
    [("", "OCPI_WORKER_URL is not set"), ("http://worker.example.org", "must be an https")],
)
def test_a_missing_or_plain_http_worker_address_stops_the_operator(monkeypatch, url, problem):
    monkeypatch.setenv("OCPI_WORKER_URL", url)
    monkeypatch.setenv("OCPI_PULL_TOKEN", PULL)
    config = handshake_config()
    seen, transport = server()
    with (
        PoliteClient(config, transport=transport, sleep=lambda _: None) as client,
        pytest.raises(FeedError, match=problem),
    ):
        client.connect_handshake(config)
    assert seen == []


def test_the_operator_counts_as_its_own_host_for_scheduling():
    assert operator_hosts(handshake_config()) == frozenset({"handshake:tesla"})


def test_a_run_reads_the_operator_at_the_handed_over_addresses(env):
    config = handshake_config()
    seen, transport = server()
    result = run.run_operator(config, transport=transport, sleep=lambda _: None)
    urls = [str(request.url).split("?")[0] for request in seen]
    assert urls[0] == WORKER + HANDOUT_PATH
    assert set(urls[1:]) == {LOCATIONS, TARIFFS}
    assert result.modules["locations"].endpoint == LOCATIONS
    assert result.requests == len(seen)


@pytest.mark.parametrize("suffix", ["/", "/ocpi/versions", "/ocpi/versions/"])
def test_a_worker_address_copied_with_a_path_still_reaches_the_handout(monkeypatch, suffix):
    monkeypatch.setenv("OCPI_WORKER_URL", WORKER + suffix)
    monkeypatch.setenv("OCPI_PULL_TOKEN", PULL)
    config = handshake_config()
    seen, transport = server()
    with PoliteClient(config, transport=transport, sleep=lambda _: None) as client:
        client.connect_handshake(config)
        assert "workers.dev" not in client.redact(WORKER + suffix)
    assert str(seen[0].url) == WORKER + HANDOUT_PATH

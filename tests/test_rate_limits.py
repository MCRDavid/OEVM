"""Tests that this project never breaks a rate limit.

Rules for every request, enforced per host:

1. Project floor: at least 1 second between requests (MIN_SECONDS_BETWEEN_REQUESTS).
2. Every limit the operator publishes, plus a 1 second safety margin (LIMIT_MARGIN_SECONDS),
   or, where the owner reads the limits as an allowance for each key, one request in hand
   in each limit's period plus that margin, at most at_once requests at once at the host.
3. Never contact a server sooner than a Retry-After it sent.

The Public Charge Point Regulations 2023 set no limit for data users (see the transparency
page), so these cover every limit that applies.

The simulations use a fake clock that only moves when the client waits or when a request
is "on the wire". Gaps are checked at the server's end, using the time each request
arrives, with uneven network delays, and windows are counted inclusively at both ends.
"""

import threading
import time
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from itertools import combinations, cycle, pairwise
from pathlib import Path

import httpx
import pytest
import yaml
from pydantic import ValidationError

from adapters import http
from adapters.http import (
    SHARED_HOST_SECONDS,
    FeedError,
    PoliteClient,
    operator_hosts,
    required_gap,
)
from adapters.ocpi_221.client import fetch_module
from adapters.replay import ReplayTransport
from pipeline import registry, run
from pipeline.registry import load_registry
from schema.operator import (
    LIMIT_MARGIN_SECONDS,
    MIN_SECONDS_BETWEEN_REQUESTS,
    Auth,
    LimitsAsAllowance,
    OperatorConfig,
    RateLimit,
)

EXAMPLE = "https://example.invalid/ocpi"
OPERATORS = load_registry()
WALL_START = datetime(2026, 10, 8, 12, 0, tzinfo=UTC)
CHARGY_FIXTURES = Path(__file__).parent / "fixtures" / "chargy"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.now += seconds

    def wall(self) -> datetime:
        return WALL_START + timedelta(seconds=self.now)


def make_config(gap: float, limits: list[dict] | None = None) -> OperatorConfig:
    return OperatorConfig.model_validate(
        {
            "id": "example_operator",
            "display_name": "Example Operator",
            "ocpi_country_code": "GB",
            "ocpi_party_id": "EXA",
            "adapter": "ocpi_221",
            "base_url": EXAMPLE,
            "auth": {"method": "none"},
            "rate_limit": {"min_seconds_between_requests": gap, "limits": limits or []},
            "supports_single_location": "unknown",
            "cors": "unknown",
            "engagement": {"status": "unknown"},
            "enabled": False,
        }
    )


def limit(requests: int, per_seconds: float, endpoint: str = "all") -> dict:
    return {
        "publisher": "Example Operator",
        "requests": requests,
        "per_seconds": per_seconds,
        "endpoint": endpoint,
        "quote": "test limit",
        "source_url": "https://example.invalid/terms",
        "checked": "2026-10-07",
    }


def without_keys(config: OperatorConfig) -> OperatorConfig:
    """The same operator with no key, so the client can start; keys do not affect timing."""
    return config.model_copy(update={"auth": Auth(method="none")})


def reads_an_allowance(config: OperatorConfig) -> bool:
    return config.limits_per_key is not None and config.limits_as_allowance is not None


def assert_within_limits(
    config: OperatorConfig, arrivals: list[float], endpoint: str | None = None
) -> None:
    """Check request arrival times at the server against the gap and every limit.

    Limits read as an allowance (limits_as_allowance) keep SHARED_HOST_SECONDS between one
    key's requests rather than the gap; with endpoint given, every request was to that
    endpoint, so only the limits that name it, or all endpoints, are checked."""
    gap = config.rate_limit.min_seconds_between_requests
    if reads_an_allowance(config):
        gap = SHARED_HOST_SECONDS
    for earlier, later in pairwise(arrivals):
        assert later - earlier >= gap - 1e-9, f"requests arrived {later - earlier:g} s apart"
    for documented in config.rate_limit.limits:
        if endpoint is not None and documented.endpoint not in ("all", endpoint):
            continue
        for start in arrivals:
            window = [t for t in arrivals if start <= t <= start + documented.per_seconds]
            assert len(window) <= documented.requests, (
                f"{len(window)} requests in {documented.per_seconds:g} s, "
                f"limit {documented.requests}"
            )


class Server:
    """A fake server: each request spends time on the wire, and arrival times are kept."""

    def __init__(self, clock: FakeClock, responses, delays=(0.0,)):
        self.clock = clock
        self.responses = list(responses)
        self.delays = cycle(delays)
        self.arrivals: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.clock.sleep(next(self.delays))  # on the way to the server
        self.arrivals.append(self.clock())
        response = self.responses.pop(0)
        self.clock.sleep(next(self.delays))  # on the way back
        return response


def client_for(config, clock, server, **kwargs) -> PoliteClient:
    return PoliteClient(
        without_keys(config),
        transport=httpx.MockTransport(server),
        sleep=clock.sleep,
        clock=clock,
        wall_clock=clock.wall,
        **kwargs,
    )


def simulate(config, responses, delays=(0.0,), url=f"{EXAMPLE}/locations") -> list[float]:
    """Keep requesting until the responses run out; return arrival times at the server."""
    clock = FakeClock()
    server = Server(clock, responses, delays)
    with client_for(config, clock, server) as client:
        while server.responses:
            sent_before = len(server.arrivals)
            try:
                client.get(url)
            except FeedError:
                if len(server.arrivals) == sent_before:
                    clock.sleep(60)  # held back by a long Retry-After; let time pass
    return server.arrivals


def busy_responses() -> list[httpx.Response]:
    """Successes mixed with retryable failures and Retry-After values of several kinds."""
    pattern = [
        httpx.Response(200, json={}),
        httpx.Response(503),
        httpx.Response(429, headers={"Retry-After": "0"}),
        httpx.Response(200, json={}),
        httpx.Response(500),
        httpx.Response(429, headers={"Retry-After": "45"}),
        httpx.Response(200, json={}),
    ]
    return pattern * 10


UNEVEN_DELAYS = (1.5, 0.05, 0.4, 0.0, 0.9, 0.01)


# The registry


def test_project_floor_and_margin_are_pinned():
    assert MIN_SECONDS_BETWEEN_REQUESTS == 1.0
    assert LIMIT_MARGIN_SECONDS == 1.0


def test_every_operator_keeps_the_floor_and_the_margin():
    for config in OPERATORS.values():
        gap = config.rate_limit.min_seconds_between_requests
        assert gap >= 1.0, config.id
        for documented in config.rate_limit.limits:
            assert gap >= documented.per_seconds / documented.requests + 1.0, config.id


@pytest.mark.parametrize(
    ("gap", "limits", "valid"),
    [
        (0.999, [], False),
        (1.0, [], True),
        (120.99, [limit(30, 3600)], False),
        (121, [limit(30, 3600)], True),
        (30.99, [limit(1, 30)], False),
        (31, [limit(1, 30)], True),
    ],
    ids=["below-floor", "at-floor", "hourly-short", "hourly-ok", "per-30s-short", "per-30s-ok"],
)
def test_validator_boundaries(gap, limits, valid):
    data = {"min_seconds_between_requests": gap, "limits": limits}
    if valid:
        RateLimit.model_validate(data)
    else:
        with pytest.raises(ValidationError):
            RateLimit.model_validate(data)


def test_client_does_not_trust_a_gap_that_skipped_validation():
    unchecked = RateLimit.model_construct(
        min_seconds_between_requests=0.1,
        limits=make_config(121, [limit(30, 3600)]).rate_limit.limits,
        limits_checked="unknown",
        notes=None,
    )
    config = make_config(2).model_copy(update={"rate_limit": unchecked})
    assert required_gap(config) == 121
    clock = FakeClock()
    server = Server(clock, [httpx.Response(200, json={})] * 40, UNEVEN_DELAYS)
    with client_for(config, clock, server) as client:
        assert client.min_interval == 121
        for _ in range(40):
            client.get(f"{EXAMPLE}/locations")
    assert_within_limits(make_config(121, [limit(30, 3600)]), server.arrivals)


# The client, simulated for every operator in the registry


@pytest.mark.parametrize("operator_id", sorted(OPERATORS))
def test_client_never_breaks_an_operators_limits(operator_id):
    config = OPERATORS[operator_id]
    arrivals = simulate(config, busy_responses(), UNEVEN_DELAYS)
    assert len(arrivals) == len(busy_responses())
    assert_within_limits(config, arrivals)


def test_operators_on_one_host_share_one_gap():
    """Without the owner's limits_per_key decision, operators on one host share its gap."""
    shared = [
        c.model_copy(update={"limits_per_key": None})
        for c in OPERATORS.values()
        if c.adapter == "eco_movement_pcpr"
    ]
    assert len(shared) == 25
    clock = FakeClock()
    server = Server(clock, [httpx.Response(200, json={})] * 10 * len(shared), UNEVEN_DELAYS)
    for config in shared:
        with keyed_client_for(config, clock, server) as client:
            for _ in range(10):
                client.get(config.endpoints["tariffs"].url)
    for config in shared:
        assert_within_limits(config, server.arrivals)


class KeyServer(Server):
    """A fake server that also keeps which key each request used."""

    def __init__(self, clock: FakeClock, responses, delays=(0.0,)):
        super().__init__(clock, responses, delays)
        self.keys: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.keys.append(request.headers.get("authorization", ""))
        return super().__call__(request)

    def arrivals_for(self, key: str) -> list[float]:
        return [t for t, k in zip(self.arrivals, self.keys, strict=True) if k == f"Token {key}"]


def keyed_client_for(config, clock, server) -> PoliteClient:
    """A client with a made-up key named after the operator, so the key shapes the timing."""
    return PoliteClient(
        config,
        transport=httpx.MockTransport(server),
        sleep=clock.sleep,
        clock=clock,
        wall_clock=clock.wall,
        key=f"made-up-{config.id}",
    )


ECO = [c for c in OPERATORS.values() if c.adapter == "eco_movement_pcpr"]
# The same networks with their limits read per key but kept as a spacing, as before the
# owner's allowance decision, and as every key falls back to after any sign of trouble.
PER_KEY = [c.model_copy(update={"limits_as_allowance": None}) for c in ECO]


def test_every_eco_movement_network_reads_its_limits_per_token_by_the_owners_decision():
    assert {str(c.limits_per_key.decided) for c in ECO if c.limits_per_key} == {"2026-10-29"}
    assert all(c.limits_per_key is not None for c in ECO)


def test_per_key_limits_keep_each_tokens_gap_and_the_host_one_request_at_a_time():
    clock = FakeClock()
    server = KeyServer(clock, [httpx.Response(200, json={})] * 5 * len(PER_KEY), UNEVEN_DELAYS)
    for config in PER_KEY:
        with keyed_client_for(config, clock, server) as client:
            for _ in range(5):
                client.get(config.endpoints["tariffs"].url)
    for config in PER_KEY:
        own = server.arrivals_for(f"made-up-{config.id}")
        assert len(own) == 5
        assert_within_limits(config, own)
    for earlier, later in pairwise(server.arrivals):
        assert later - earlier >= SHARED_HOST_SECONDS - 1e-9
    # Each network waits only for its own gap: 4 gaps each, one network after another.
    assert server.arrivals[-1] < len(PER_KEY) * 4 * 125 + len(PER_KEY) * 10


def test_per_key_clients_used_in_turn_still_keep_the_host_floor_and_each_gap():
    first, second = PER_KEY[0], PER_KEY[1]
    clock = FakeClock()
    server = KeyServer(clock, [httpx.Response(200, json={})] * 6)
    with keyed_client_for(first, clock, server) as a, keyed_client_for(second, clock, server) as b:
        for _ in range(3):
            a.get(first.endpoints["locations"].url)
            b.get(second.endpoints["locations"].url)
    assert server.arrivals[1] - server.arrivals[0] == pytest.approx(SHARED_HOST_SECONDS)
    for config in (first, second):
        assert_within_limits(config, server.arrivals_for(f"made-up-{config.id}"))


def test_a_wait_the_server_asks_of_one_key_holds_back_every_key_on_the_host():
    first, second = ECO[0], ECO[1]
    clock = FakeClock()
    server = KeyServer(clock, [httpx.Response(429, headers={"Retry-After": "3600"})])
    with keyed_client_for(first, clock, server) as a, keyed_client_for(second, clock, server) as b:
        with pytest.raises(FeedError, match="asked this project to wait"):
            a.get(first.endpoints["locations"].url)
        with pytest.raises(FeedError, match="asked this project to wait"):
            b.get(second.endpoints["locations"].url)
    assert len(server.arrivals) == 1


def test_keys_fetched_together_take_turns_at_the_host(monkeypatch):
    """Real threads, one per key, as pipeline.run fetches per-key operators together.

    Gaps are scaled down so the test is quick: requests never overlap, each starts at least
    the host floor after the last one finished, each key keeps its own gap, and the keys
    interleave rather than waiting for one another to finish."""
    monkeypatch.setattr(http, "SHARED_HOST_SECONDS", 0.02)
    gap, keys, per_key = 0.3, PER_KEY[:4], 3
    lock, seen = threading.Lock(), []

    def answer(request: httpx.Request) -> httpx.Response:
        start = time.monotonic()
        time.sleep(0.005)
        with lock:
            seen.append((start, time.monotonic(), request.headers["authorization"]))
        return httpx.Response(200, json={})

    def fetch(config):
        with PoliteClient(
            config, transport=httpx.MockTransport(answer), key=f"made-up-{config.id}"
        ) as client:
            client.min_interval = gap
            for _ in range(per_key):
                client.get(config.endpoints["locations"].url)

    began = time.monotonic()
    threads = [threading.Thread(target=fetch, args=(config,)) for config in keys]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    took = time.monotonic() - began
    seen.sort()
    assert len(seen) == len(keys) * per_key
    for (_, finished, _), (started, _, _) in pairwise(seen):
        assert started >= finished + 0.02 - 1e-3
    for config in keys:
        own = [(s, f) for s, f, k in seen if k == f"Token made-up-{config.id}"]
        assert len(own) == per_key
        for (_, finished), (started, _) in pairwise(own):
            assert started >= finished + gap - 1e-3
    # One key after another would take at least len(keys) * (per_key - 1) gaps.
    assert took < len(keys) * (per_key - 1) * gap


def test_only_groups_whose_every_operator_reads_limits_per_key_take_turns():
    eco = [c for c in ECO if c.enabled]
    assert run.takes_turns(eco)
    assert not run.takes_turns(eco[:1])
    mixed = [eco[0].model_copy(update={"limits_per_key": None}), *eco[1:]]
    assert not run.takes_turns(mixed)
    groups = run.host_groups([c for c in OPERATORS.values() if c.enabled])
    assert [sorted(c.id for c in g) for g in groups if run.takes_turns(g)] == [
        sorted(c.id for c in eco)
    ]


def test_per_key_limits_need_a_key_and_every_operator_on_the_host_to_agree():
    config = OPERATORS["ubitricity"]
    with pytest.raises(ValidationError, match="limits_per_key needs a key"):
        OperatorConfig.model_validate(config.model_dump(mode="json") | {"auth": {"method": "none"}})
    operators = load_registry()
    operators["pod"] = operators["pod"].model_copy(update={"limits_per_key": None})
    assert registry._per_key_problems(load_registry()) == []
    assert registry._per_key_problems(operators) == [
        "operators on open-chargepoints.com must all record limits_per_key, or none of them"
    ]


def test_every_eco_movement_network_reads_its_limits_as_an_allowance_by_the_owners_decision():
    assert all(c.limits_as_allowance is not None for c in ECO)
    assert {(str(c.limits_as_allowance.decided), c.limits_as_allowance.at_once) for c in ECO} == {
        ("2026-10-29", 5)
    }


def test_an_allowance_lets_a_key_send_its_pages_close_together_but_no_more_than_it_allows():
    config = OPERATORS["ubitricity"]
    clock = FakeClock()
    server = KeyServer(clock, [httpx.Response(200, json={})] * 40, UNEVEN_DELAYS)
    with keyed_client_for(config, clock, server) as client:
        for _ in range(40):
            client.get(config.endpoints["locations"].url)
    arrivals = server.arrivals
    assert_within_limits(config, arrivals, "locations")
    # 29 of the 30 an hour come close together; the 30th waits for the hour to pass.
    assert arrivals[28] < 29 * 5
    assert arrivals[29] - arrivals[0] > 3600


def test_an_allowance_is_counted_for_each_endpoint_its_limit_names():
    config = OPERATORS["ubitricity"]
    clock = FakeClock()
    server = KeyServer(clock, [httpx.Response(200, json={})] * 32)
    with keyed_client_for(config, clock, server) as client:
        for _ in range(29):
            client.get(config.endpoints["locations"].url)
        client.get(config.endpoints["tariffs"].url)
        client.get(config.endpoints["statuses"].url)
        # A request to none of the operator file's endpoints counts towards every limit.
        client.get("https://open-chargepoints.com/api/other")
    arrivals = server.arrivals
    assert arrivals[29] - arrivals[28] == pytest.approx(SHARED_HOST_SECONDS)
    assert arrivals[30] - arrivals[29] == pytest.approx(SHARED_HOST_SECONDS)
    assert arrivals[31] - arrivals[0] > 3600


def test_a_key_reading_its_limits_as_an_allowance_keeps_them_through_errors_and_waits():
    config = OPERATORS["ubitricity"]
    clock = FakeClock()
    server = KeyServer(clock, busy_responses(), UNEVEN_DELAYS)
    with keyed_client_for(config, clock, server) as client:
        while server.responses:
            sent_before = len(server.arrivals)
            try:
                client.get(config.endpoints["locations"].url)
            except FeedError:
                if len(server.arrivals) == sent_before:
                    clock.sleep(60)
    assert len(server.arrivals) == len(busy_responses())
    assert_within_limits(config, server.arrivals, "locations")


def test_any_sign_of_trouble_puts_every_key_back_to_its_gap_for_the_rest_of_the_run():
    first, second = ECO[0], ECO[1]
    clock = FakeClock()
    ok = httpx.Response(200, json={})
    server = KeyServer(clock, [ok, httpx.Response(503), ok, ok, ok, ok])
    with keyed_client_for(first, clock, server) as a, keyed_client_for(second, clock, server) as b:
        a.get(first.endpoints["locations"].url)
        a.get(first.endpoints["locations"].url)  # HTTP 503, then a retry
        b.get(second.endpoints["locations"].url)
        b.get(second.endpoints["locations"].url)
        a.get(first.endpoints["locations"].url)
    own_a = server.arrivals_for(f"made-up-{first.id}")
    own_b = server.arrivals_for(f"made-up-{second.id}")
    assert own_a[1] - own_a[0] == pytest.approx(SHARED_HOST_SECONDS)
    assert own_a[2] - own_a[1] >= 125 - 1e-9
    assert own_a[3] - own_a[2] >= 125 - 1e-9
    assert own_b[1] - own_b[0] >= 125 - 1e-9
    for earlier, later in pairwise(server.arrivals):
        assert later - earlier >= SHARED_HOST_SECONDS - 1e-9


def test_a_refusal_not_retried_still_ends_the_allowance_for_every_key():
    first, second = ECO[0], ECO[1]
    clock = FakeClock()
    ok = httpx.Response(200, json={})
    server = KeyServer(clock, [httpx.Response(403), ok, ok])
    with keyed_client_for(first, clock, server) as a, keyed_client_for(second, clock, server) as b:
        assert a.get(first.endpoints["locations"].url).status_code == 403
        b.get(second.endpoints["locations"].url)
        b.get(second.endpoints["locations"].url)
    own_b = server.arrivals_for(f"made-up-{second.id}")
    assert own_b[1] - own_b[0] >= 125 - 1e-9


def test_a_burst_still_counts_once_every_key_is_back_to_its_gap():
    """A key that sent most of its hour's allowance close together and then met trouble
    goes on at its gap, and the hour that holds the burst still holds no more than the
    limit allows."""
    config = OPERATORS["ubitricity"]
    clock = FakeClock()
    ok = httpx.Response(200, json={})
    server = KeyServer(clock, [ok] * 28 + [httpx.Response(503)] + [ok] * 40)
    with keyed_client_for(config, clock, server) as client:
        while server.responses:
            client.get(config.endpoints["locations"].url)
    arrivals = server.arrivals
    assert len(arrivals) == 69
    # The burst, then the gap after the trouble, kept for the rest of the run.
    assert arrivals[27] < 28 * 5
    for earlier, later in pairwise(arrivals[28:]):
        assert later - earlier >= 125 - 1e-9
    # 29 of the 30 an hour were used by the burst and the retry; the next waits the hour out.
    assert arrivals[29] - arrivals[0] > 3600
    for start in arrivals:
        assert len([t for t in arrivals if start <= t <= start + 3600]) <= 30


def test_a_wait_asked_of_one_key_holds_a_request_already_waiting_for_its_turn():
    """Two keys within their allowance, each on its own thread. While the second waits
    the second it leaves after the first one's start, the first one's answer asks for a
    wait: the second is not sent until that wait has passed."""
    first, second = ECO[0], ECO[1]
    clock = FakeClock()
    in_flight, waiting, answered = threading.Event(), threading.Event(), threading.Event()
    arrivals: list[tuple[float, str]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        key = request.headers["authorization"]
        arrivals.append((clock(), key))
        if key == f"Token made-up-{first.id}":
            in_flight.set()
            assert waiting.wait(5)
            return httpx.Response(429, headers={"Retry-After": "60"})
        return httpx.Response(200, json={})

    def wait_for_the_answer(seconds: float) -> None:
        # The second key's first wait is for its turn to start: the first key's answer
        # arrives, and is dealt with, while it waits.
        if not waiting.is_set():
            waiting.set()
            assert answered.wait(5)
        clock.sleep(seconds)

    def client(config, sleep, **kwargs) -> PoliteClient:
        return PoliteClient(
            config,
            transport=httpx.MockTransport(answer),
            sleep=sleep,
            clock=clock,
            wall_clock=clock.wall,
            key=f"made-up-{config.id}",
            **kwargs,
        )

    def ask_first() -> None:
        with client(first, clock.sleep, max_retries=0) as a, pytest.raises(FeedError):
            a.get(first.endpoints["locations"].url)
        answered.set()

    thread = threading.Thread(target=ask_first)
    thread.start()
    assert in_flight.wait(5)
    with client(second, wait_for_the_answer) as b:
        b.get(second.endpoints["locations"].url)
    thread.join(5)
    assert [key for _, key in arrivals] == [
        f"Token made-up-{first.id}",
        f"Token made-up-{second.id}",
    ]
    assert arrivals[1][0] >= arrivals[0][0] + 60


def test_after_trouble_no_request_starts_while_an_earlier_one_is_on_its_way(monkeypatch):
    """Real threads. One key's request is slow; another key's fails meanwhile, which puts
    every key back to one request at a time. The retry waits for the slow request to
    finish, and for the host's gap after it."""
    monkeypatch.setattr(http, "SHARED_HOST_SECONDS", 0.02)
    monkeypatch.setattr(http, "MIN_SECONDS_BETWEEN_REQUESTS", 0.005)
    slow, failing = ECO[0], ECO[1]
    lock, seen = threading.Lock(), []
    failed_once = threading.Event()

    def answer(request: httpx.Request) -> httpx.Response:
        key = request.headers["authorization"]
        start = time.monotonic()
        if key == f"Token made-up-{slow.id}":
            time.sleep(0.4)
            status = 200
        elif not failed_once.is_set():
            failed_once.set()
            status = 503
        else:
            status = 200
        with lock:
            seen.append((start, time.monotonic(), key, status))
        return httpx.Response(status, json={})

    def fetch(config):
        with PoliteClient(
            config,
            transport=httpx.MockTransport(answer),
            key=f"made-up-{config.id}",
            backoff_seconds=0.01,
        ) as client:
            client.min_interval = 0.05
            client.get(config.endpoints["locations"].url)

    threads = [threading.Thread(target=fetch, args=(config,)) for config in (slow, failing)]
    threads[0].start()
    time.sleep(0.05)  # the slow request is on its way
    threads[1].start()
    for thread in threads:
        thread.join(10)
    assert [status for _, _, _, status in sorted(seen)] == [200, 503, 200]
    slow_done = next(done for _, done, key, _ in seen if key == f"Token made-up-{slow.id}")
    retry_start = max(start for start, _, key, _ in seen if key != f"Token made-up-{slow.id}")
    assert retry_start >= slow_done + 0.02 - 1e-3


def test_the_end_of_the_allowance_is_said_once_by_the_client_that_saw_it():
    first, second = ECO[0], ECO[1]
    clock = FakeClock()
    ok = httpx.Response(200, json={})
    server = KeyServer(clock, [ok, httpx.Response(503), ok, httpx.Response(503), ok])
    said: list[str] = []
    with keyed_client_for(first, clock, server) as a, keyed_client_for(second, clock, server) as b:
        a._notice = said.append
        a.get(first.endpoints["locations"].url)
        a.get(first.endpoints["locations"].url)  # HTTP 503, then a retry
        b.get(second.endpoints["locations"].url)  # HTTP 503 again, then a retry
        url = "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/"
        assert a.events == [
            f"{url} answered HTTP 503, so every key on that host is back to its gap "
            "(125 s for this one), one request at a time, for the rest of this run",
            f"HTTP 503 from {url}; tried again",
        ]
        assert said == a.events
        assert b.events == [f"HTTP 503 from {url}; tried again"]


LOCATIONS = "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/"


def without_slowing_only_the_refused_key(config: OperatorConfig) -> OperatorConfig:
    allowance = config.limits_as_allowance.model_copy(update={"slow_only_refused_key": None})
    return config.model_copy(update={"limits_as_allowance": allowance})


def test_every_eco_movement_network_records_the_owners_decision_to_slow_only_the_refused_key():
    decisions = [c.limits_as_allowance.slow_only_refused_key for c in ECO]
    assert None not in decisions
    assert {str(decision.decided) for decision in decisions} == {"2026-11-15"}


def test_a_429_that_names_no_wait_slows_only_the_key_that_got_it():
    first, second = ECO[0], ECO[1]
    clock = FakeClock()
    ok = httpx.Response(200, json={})
    server = KeyServer(clock, [ok, httpx.Response(429), ok, ok, ok, ok])
    with keyed_client_for(first, clock, server) as a, keyed_client_for(second, clock, server) as b:
        a.get(first.endpoints["locations"].url)
        a.get(first.endpoints["locations"].url)  # HTTP 429 naming no wait, then a retry
        b.get(second.endpoints["locations"].url)
        b.get(second.endpoints["locations"].url)
        a.get(first.endpoints["locations"].url)
    own_a = server.arrivals_for(f"made-up-{first.id}")
    own_b = server.arrivals_for(f"made-up-{second.id}")
    assert own_a[1] - own_a[0] == pytest.approx(SHARED_HOST_SECONDS)
    # The retry waits for the key's own gap, and the key keeps it for the rest of the run.
    assert own_a[2] - own_a[1] >= 125 - 1e-9
    assert own_a[3] - own_a[2] >= 125 - 1e-9
    # The other key keeps its allowance, and nothing holds the host.
    assert own_b[1] - own_b[0] == pytest.approx(SHARED_HOST_SECONDS)
    host = http.host_timer(LOCATIONS)
    assert not host.spaced
    assert host.not_before is None
    assert a.events == [
        f"{LOCATIONS} answered HTTP 429 and named no wait, so this key alone is back to its "
        "gap (125 s) for the rest of this run, and the other keys on that host keep their "
        "allowance (the owner's decision of 15 November 2026)",
        f"HTTP 429 from {LOCATIONS}; tried again",
    ]
    assert b.events == []
    for earlier, later in pairwise(server.arrivals):
        assert later - earlier >= MIN_SECONDS_BETWEEN_REQUESTS - 1e-9


@pytest.mark.parametrize(
    "headers",
    [
        {"Retry-After": "10"},
        {"RateLimit-Remaining": "0", "RateLimit-Reset": "30"},
        {"X-RateLimit-Remaining": "0"},
        {"X-RateLimit-Reset": "30"},
    ],
)
def test_a_429_that_names_a_wait_or_says_none_are_left_still_puts_every_key_back(headers):
    first, second = ECO[0], ECO[1]
    clock = FakeClock()
    ok = httpx.Response(200, json={})
    server = KeyServer(clock, [ok, httpx.Response(429, headers=headers), ok, ok, ok])
    with keyed_client_for(first, clock, server) as a, keyed_client_for(second, clock, server) as b:
        a.get(first.endpoints["locations"].url)
        a.get(first.endpoints["locations"].url)  # HTTP 429, then a retry
        b.get(second.endpoints["locations"].url)
        b.get(second.endpoints["locations"].url)
    own_b = server.arrivals_for(f"made-up-{second.id}")
    assert own_b[1] - own_b[0] >= 125 - 1e-9
    assert http.host_timer(LOCATIONS).spaced
    assert "every key on that host is back to its gap" in a.events[0]


def test_without_the_owners_decision_a_429_that_names_no_wait_puts_every_key_back():
    first, second = (without_slowing_only_the_refused_key(c) for c in ECO[:2])
    clock = FakeClock()
    ok = httpx.Response(200, json={})
    server = KeyServer(clock, [ok, httpx.Response(429), ok, ok, ok])
    with keyed_client_for(first, clock, server) as a, keyed_client_for(second, clock, server) as b:
        a.get(first.endpoints["locations"].url)
        a.get(first.endpoints["locations"].url)  # HTTP 429, then a retry
        b.get(second.endpoints["locations"].url)
        b.get(second.endpoints["locations"].url)
    own_b = server.arrivals_for(f"made-up-{second.id}")
    assert own_b[1] - own_b[0] >= 125 - 1e-9
    assert http.host_timer(LOCATIONS).spaced


def test_other_trouble_after_a_key_was_slowed_alone_still_puts_every_key_back():
    first, second, third = ECO[0], ECO[1], ECO[2]
    clock = FakeClock()
    ok = httpx.Response(200, json={})
    server = KeyServer(clock, [httpx.Response(429), ok, httpx.Response(503), ok, ok, ok])
    with (
        keyed_client_for(first, clock, server) as a,
        keyed_client_for(second, clock, server) as b,
        keyed_client_for(third, clock, server) as c,
    ):
        a.get(first.endpoints["locations"].url)  # HTTP 429 naming no wait, then a retry
        b.get(second.endpoints["locations"].url)  # HTTP 503, then a retry
        c.get(third.endpoints["locations"].url)
        c.get(third.endpoints["locations"].url)
    own_b = server.arrivals_for(f"made-up-{second.id}")
    own_c = server.arrivals_for(f"made-up-{third.id}")
    assert own_b[1] - own_b[0] >= 125 - 1e-9
    assert own_c[1] - own_c[0] >= 125 - 1e-9
    assert http.host_timer(LOCATIONS).spaced
    assert b.events[0].startswith(f"{LOCATIONS} answered HTTP 503, so every key")


def test_while_a_key_slowed_alone_waits_the_other_keys_go_on(monkeypatch):
    """Real threads, floors scaled down. One key's first request is answered HTTP 429
    naming no wait; another key's three requests are all sent while it waits for its gap."""
    monkeypatch.setattr(http, "SHARED_HOST_SECONDS", 0.02)
    monkeypatch.setattr(http, "MIN_SECONDS_BETWEEN_REQUESTS", 0.005)
    slowed, other = ECO[0], ECO[1]
    lock, seen = threading.Lock(), []
    refused = threading.Event()

    def answer(request: httpx.Request) -> httpx.Response:
        key = request.headers["authorization"]
        status = 200
        if key == f"Token made-up-{slowed.id}" and not refused.is_set():
            status = 429
        with lock:
            seen.append((time.monotonic(), key, status))
        if status == 429:
            refused.set()
        return httpx.Response(status, json={})

    def fetch(config, times: int) -> None:
        with PoliteClient(
            config,
            transport=httpx.MockTransport(answer),
            key=f"made-up-{config.id}",
            backoff_seconds=0.01,
        ) as client:
            client.min_interval = 0.5
            for _ in range(times):
                client.get(config.endpoints["locations"].url)

    first = threading.Thread(target=fetch, args=(slowed, 1))
    first.start()
    assert refused.wait(5)
    second = threading.Thread(target=fetch, args=(other, 3))
    second.start()
    for thread in (first, second):
        thread.join(10)
    refused_at = next(at for at, _, status in seen if status == 429)
    retried_at = max(at for at, key, _ in seen if key == f"Token made-up-{slowed.id}")
    others = [at for at, key, _ in seen if key == f"Token made-up-{other.id}"]
    assert retried_at >= refused_at + 0.5 - 1e-3
    assert len(others) == 3
    assert max(others) < retried_at


def test_keys_fetched_together_within_their_allowance_send_at_most_five_at_once(monkeypatch):
    """Real threads, one per key, as pipeline.run fetches them. Floors are scaled down so
    the test is quick: requests overlap, never more than five at once, their starts at
    least the floor apart, and each key's next request waits for its last one to finish."""
    monkeypatch.setattr(http, "SHARED_HOST_SECONDS", 0.02)
    monkeypatch.setattr(http, "MIN_SECONDS_BETWEEN_REQUESTS", 0.005)
    keys, per_key, answer_seconds = ECO[:8], 3, 0.1
    lock, seen, busy, most = threading.Lock(), [], [0], [0]

    def answer(request: httpx.Request) -> httpx.Response:
        start = time.monotonic()
        with lock:
            busy[0] += 1
            most[0] = max(most[0], busy[0])
        time.sleep(answer_seconds)
        with lock:
            busy[0] -= 1
            seen.append((start, time.monotonic(), request.headers["authorization"]))
        return httpx.Response(200, json={})

    def fetch(config):
        with PoliteClient(
            config, transport=httpx.MockTransport(answer), key=f"made-up-{config.id}"
        ) as client:
            for _ in range(per_key):
                client.get(config.endpoints["locations"].url)

    began = time.monotonic()
    threads = [threading.Thread(target=fetch, args=(config,)) for config in keys]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    took = time.monotonic() - began
    assert len(seen) == len(keys) * per_key
    assert 1 < most[0] <= 5
    starts = sorted(start for start, _, _ in seen)
    for earlier, later in pairwise(starts):
        assert later - earlier >= 0.005 - 1e-3
    for config in keys:
        own = sorted((s, f) for s, f, k in seen if k == f"Token made-up-{config.id}")
        assert len(own) == per_key
        for (_, finished), (started, _) in pairwise(own):
            assert started >= finished + 0.02 - 1e-3
    # One request at a time would take at least every answer's time, one after another.
    assert took < len(keys) * per_key * answer_seconds


def test_an_allowance_needs_limits_per_key_and_every_operator_on_the_host_to_agree():
    config = OPERATORS["ubitricity"]
    with pytest.raises(ValidationError, match="limits_as_allowance needs limits_per_key"):
        OperatorConfig.model_validate(config.model_dump(mode="json") | {"limits_per_key": None})
    with pytest.raises(ValidationError, match="less than or equal to 5"):
        LimitsAsAllowance.model_validate(
            config.limits_as_allowance.model_dump(mode="json") | {"at_once": 6}
        )
    operators = load_registry()
    assert registry._per_key_problems(operators) == []
    problem = (
        "operators on open-chargepoints.com must all record limits_as_allowance with the "
        "same at_once and slow_only_refused_key, or none of them"
    )
    operators["pod"] = operators["pod"].model_copy(update={"limits_as_allowance": None})
    assert registry._per_key_problems(operators) == [problem]
    four = config.limits_as_allowance.model_copy(update={"at_once": 4})
    operators["pod"] = operators["pod"].model_copy(update={"limits_as_allowance": four})
    assert registry._per_key_problems(operators) == [problem]
    operators["pod"] = without_slowing_only_the_refused_key(OPERATORS["pod"])
    assert registry._per_key_problems(operators) == [problem]


def test_a_strict_hourly_limit_holds_at_the_boundary_with_network_delays():
    config = make_config(121, [limit(30, 3600, "tariffs"), limit(1, 30, "statuses")])
    arrivals = simulate(config, busy_responses(), UNEVEN_DELAYS)
    assert_within_limits(config, arrivals)


def test_paging_through_a_whole_feed_stays_within_limits():
    config = make_config(121, [limit(30, 3600)])
    clock, arrivals, delays = FakeClock(), [], cycle(UNEVEN_DELAYS)
    pages = 75

    def handler(request: httpx.Request) -> httpx.Response:
        clock.sleep(next(delays))
        arrivals.append(clock())
        offset = int(request.url.params.get("offset", 0))
        headers = {"X-Total-Count": str(pages)}
        if offset + 1 < pages:
            headers["Link"] = f'<{EXAMPLE}/tariffs?offset={offset + 1}>; rel="next"'
        clock.sleep(next(delays))
        return httpx.Response(200, headers=headers, json={"status_code": 1000, "data": [{}]})

    with PoliteClient(
        config, transport=httpx.MockTransport(handler), sleep=clock.sleep, clock=clock
    ) as client:
        result = fetch_module(client, "tariffs", f"{EXAMPLE}/tariffs")
    assert result.complete and len(result.records) == pages
    assert_within_limits(config, arrivals)


# Retry-After


def test_a_retry_after_within_our_wait_is_honoured():
    arrivals = simulate(
        make_config(2),
        [httpx.Response(503, headers={"Retry-After": "90"}), httpx.Response(200, json={})],
    )
    assert arrivals[1] - arrivals[0] >= 90


def test_a_retry_after_on_the_final_attempt_is_honoured():
    config = make_config(2)
    clock = FakeClock()
    responses = [httpx.Response(503)] * 3 + [
        httpx.Response(429, headers={"Retry-After": "300"}),
        httpx.Response(200, json={}),
    ]
    server = Server(clock, responses)
    with client_for(config, clock, server) as client:
        with pytest.raises(FeedError, match="the server asked to wait 300 s"):
            client.get(f"{EXAMPLE}/locations")
        client.get(f"{EXAMPLE}/tariffs")
    assert server.arrivals[4] - server.arrivals[3] >= 300


def test_a_retry_after_given_as_a_date_is_honoured():
    config = make_config(2)
    clock = FakeClock()
    when = format_datetime(WALL_START + timedelta(seconds=240), usegmt=True)
    responses = [httpx.Response(503, headers={"Retry-After": when}), httpx.Response(200)]
    server = Server(clock, responses)
    with client_for(config, clock, server) as client:
        client.get(f"{EXAMPLE}/locations")
    assert server.arrivals[1] - server.arrivals[0] >= 240


@pytest.mark.parametrize("value", ["soon", "120.0", b"\xb2", "9" * 400])
def test_an_unreadable_or_huge_retry_after_is_treated_as_a_long_wait(value):
    config = make_config(2)
    clock = FakeClock()
    responses = [httpx.Response(429, headers={"Retry-After": value}), httpx.Response(200)]
    server = Server(clock, responses)
    with client_for(config, clock, server) as client, pytest.raises(FeedError):
        client.get(f"{EXAMPLE}/locations")
    assert len(server.arrivals) == 1  # nothing more is sent


def test_a_long_retry_after_holds_back_every_client_for_that_host():
    config = make_config(2)
    clock = FakeClock()
    server = Server(
        clock, [httpx.Response(429, headers={"Retry-After": "3600"}), httpx.Response(200)]
    )
    with (
        client_for(config, clock, server) as first,
        pytest.raises(FeedError, match="asked this project to wait"),
    ):
        first.get(f"{EXAMPLE}/locations")
    clock.sleep(1800)
    with client_for(config, clock, server) as second:
        with pytest.raises(FeedError, match="asked this project to wait"):
            second.get(f"{EXAMPLE}/tariffs")  # nothing is sent during the wait
        assert len(server.arrivals) == 1
        clock.sleep(1800)
        assert second.get(f"{EXAMPLE}/tariffs").status_code == 200
    assert server.arrivals[1] - server.arrivals[0] >= 3600


@pytest.mark.parametrize("status", [200, 403, 404])
def test_a_retry_after_on_an_answer_that_is_not_retried_is_still_honoured(status):
    """A first request that is refused, or any other answer handed straight back, can
    carry a Retry-After too: the next request to the host, from this operator or another
    on it, waits for it."""
    config = make_config(2)
    clock = FakeClock()
    server = Server(
        clock,
        [httpx.Response(status, headers={"Retry-After": "120"}), httpx.Response(200, json={})],
    )
    with client_for(config, clock, server) as first:
        assert first.get(f"{EXAMPLE}/locations").status_code == status
        assert first.events == []
    with client_for(config, clock, server) as second:
        second.get(f"{EXAMPLE}/tariffs")
    assert server.arrivals[1] - server.arrivals[0] >= 120


def test_every_retry_is_kept_for_the_run_log_with_what_the_server_answered():
    config = make_config(2)
    clock = FakeClock()
    responses = [
        httpx.Response(503),
        httpx.Response(429, headers={"Retry-After": "30"}),
        httpx.Response(200, json={}),
    ]
    said: list[str] = []
    server = Server(clock, responses)
    with client_for(config, clock, server, notice=said.append) as client:
        client.get(f"{EXAMPLE}/locations?token=made-up")
        assert client.events == [
            f"HTTP 503 from {EXAMPLE}/locations?token=REDACTED; tried again",
            f"HTTP 429 from {EXAMPLE}/locations?token=REDACTED; the server asked to wait "
            "30 s; tried again",
        ]
    assert said == client.events


def test_a_connection_error_that_is_retried_is_kept_for_the_run_log():
    config = make_config(2)
    clock = FakeClock()
    calls = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(clock())
        if len(calls) == 1:
            raise httpx.ConnectError("made-up failure")
        return httpx.Response(200, json={})

    with client_for(config, clock, answer) as client:
        client.get(f"{EXAMPLE}/locations")
        assert client.events == [f"ConnectError from {EXAMPLE}/locations; tried again"]
    assert calls[1] - calls[0] >= 5


# The runner used by --live


class TimedReplay(ReplayTransport):
    def __init__(self, directory: Path, clock: FakeClock):
        super().__init__(directory)
        self.clock = clock
        self.arrivals: list[float] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.arrivals.append(self.clock())
        return super().handle_request(request)


def test_the_live_runner_spaces_requests_across_modules():
    config = OPERATORS["chargy"]
    clock = FakeClock()
    transport = TimedReplay(CHARGY_FIXTURES, clock)
    result = run.run_operator(
        config, transport=transport, sleep=clock.sleep, clock=clock, page_size=2, max_pages=2
    )
    assert result.requests == 4
    assert_within_limits(config, transport.arrivals)


def test_live_mode_uses_the_real_clock(monkeypatch):
    captured = {}

    class Capture:
        def __init__(self, config, **kwargs):
            captured.update(kwargs)
            raise run.FeedError("stopped by the test")

    monkeypatch.setattr(run, "PoliteClient", Capture)
    assert run.main(["--live", "chargy"]) == 1
    assert captured["sleep"] is time.sleep
    assert captured["clock"] is time.monotonic


# Fetching operators on different hosts at the same time (pipeline.run.host_groups)


def test_operators_that_share_a_host_are_in_one_group():
    groups = run.host_groups([OPERATORS[i] for i in sorted(OPERATORS)])
    ids = [[config.id for config in group] for group in groups]
    shared = sorted(i for i, c in OPERATORS.items() if c.adapter == "eco_movement_pcpr")
    assert shared in ids
    assert ["chargy"] in ids and ["jolt"] in ids
    # Every host is in exactly one group.
    hosts = [set().union(*(operator_hosts(c) for c in group)) for group in groups]
    assert all(not (a & b) for a, b in combinations(hosts, 2))


def test_relayed_operators_share_the_relay_and_are_grouped():
    relay = OPERATORS["geniepoint"].relay
    one = make_config(2, []).model_copy(update={"id": "one", "relay": relay})
    other = OPERATORS["chargy"].model_copy(update={"relay": relay})
    groups = run.host_groups([one, OPERATORS["jolt"], other])
    assert [[c.id for c in group] for group in groups] == [["one", "chargy"], ["jolt"]]


def test_a_host_shared_through_a_third_operator_joins_the_groups():
    def on(operator_id, *hosts):
        data = make_config(2, []).model_dump()
        data.update(id=operator_id, base_url="unknown")
        data["endpoints"] = {
            module: {"url": f"https://{host}/ocpi", "status": "documented"}
            for module, host in zip(("locations", "tariffs"), hosts, strict=False)
        }
        return OperatorConfig.model_validate(data)

    a, b, c = on("a", "one.example"), on("b", "two.example"), on("c", "two.example", "one.example")
    assert [[x.id for x in g] for g in run.host_groups([a, b, c])] == [["a", "b", "c"]]
    assert len(run.host_groups([a, b])) == 2


def test_the_live_run_never_fetches_one_host_twice_at_once(monkeypatch, capsys):
    """Every operator in the registry switched on, with each fetch taking a little while.

    Operators whose limits the owner reads per key are the one exception: they are
    fetched together, and their client sends the host one request at a time (tested
    below with real threads)."""
    everyone = {i: c.model_copy(update={"enabled": True}) for i, c in OPERATORS.items()}
    monkeypatch.setattr(run, "load_registry", lambda: everyone)
    lock, busy, most, together = threading.Lock(), set(), [0], [0, 0]
    replayed = {r.operator_id: r for r in run.run_fixtures(OPERATORS)}

    def fake(config, **kwargs):
        hosts = operator_hosts(config)
        per_key = config.limits_per_key is not None
        with lock:
            if per_key:
                together[0] += 1
                together[1] = max(together[1], together[0])
            else:
                assert not busy & hosts, f"{config.id} started while its host was in use"
                busy.update(hosts)
            most[0] = max(most[0], len(busy))
        time.sleep(0.02)
        with lock:
            if per_key:
                together[0] -= 1
            else:
                busy.difference_update(hosts)
        if config.id in replayed:
            return replayed[config.id]
        raise FeedError(f"{config.id}: not recorded")

    monkeypatch.setattr(run, "run_operator", fake)
    assert run.main(["--live", "all"]) == run.EXIT_SOME_FAILED
    # Groups really did run at the same time, and the per-key operators together.
    assert most[0] > len(operator_hosts(OPERATORS["chargy"]))
    assert together[1] > 1
    shown = capsys.readouterr()
    # Results are reported in registry order, whatever order the groups finish in.
    reported = [line.split(":")[0] for line in shown.out.splitlines() if ": fetched " in line]
    assert reported == sorted(replayed)


@pytest.mark.parametrize("seconds", [None, 120])
def test_a_slow_server_gets_the_time_its_operator_file_gives(seconds):
    """A server that takes longer than a minute is waited for, not asked again."""
    waits = []

    def answer(request: httpx.Request) -> httpx.Response:
        waits.append(request.extensions["timeout"])
        return httpx.Response(200, json={})

    config = make_config(gap=2)
    if seconds:
        config = config.model_copy(update={"answer_timeout_seconds": seconds})
    with PoliteClient(config, transport=httpx.MockTransport(answer)) as client:
        client.get(EXAMPLE)
    assert waits[0]["read"] == (seconds or 60)
    assert waits[0]["connect"] == 60


@pytest.mark.parametrize("seconds", [30, 121])
def test_the_time_to_answer_stays_between_one_and_two_minutes(seconds):
    values = OPERATORS["chargy"].model_dump(mode="json") | {"answer_timeout_seconds": seconds}
    with pytest.raises(ValidationError, match="answer_timeout_seconds"):
        OperatorConfig.model_validate(values)


def test_slow_operators_on_one_host_fit_in_a_status_refresh():
    """Even if none of a slow host's operators is answered, all their attempts end in time."""
    workflow = Path(__file__).parent.parent / ".github" / "workflows" / "refresh-statuses.yml"
    job = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["refresh"]
    enabled = [config for config in OPERATORS.values() if config.enabled]
    slow = [config for config in enabled if config.answer_timeout_seconds > 60]
    assert slow
    attempts, backoff = 4, 5 + 10 + 20
    for host in set().union(*(operator_hosts(config) for config in slow)):
        seconds = sum(
            attempts * config.answer_timeout_seconds + backoff
            for config in enabled
            if host in operator_hosts(config)
        )
        assert seconds < (job["timeout-minutes"] - 10) * 60, host

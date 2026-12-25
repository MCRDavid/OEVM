"""A polite HTTP client for operator feeds.

- Identifies the project in the User-Agent header.
- Leaves at least the operator's gap between requests, measured from when the previous
  response finished, so network delays can never squeeze two requests closer together
  at the server's end.
- Keeps one timer per host, shared by every client in the process, so operators served
  from the same host share one gap and one Retry-After. Where the owner has recorded
  limits_per_key in an operator file, that operator's gap is kept for its own key instead,
  while the host still gets one request at a time, at least SHARED_HOST_SECONDS apart, and
  any wait the server asks for holds back every key on it (ADR 0003, amended). Such
  operators may be fetched at the same time (pipeline.run): each waits for its own key's
  gap, then takes the host's turn, so their requests never overlap.
- Where the owner has also recorded limits_as_allowance, each key keeps within its limits
  as an allowance instead of a spacing: no more requests in any period of a limit's
  length, plus the margin, than one fewer than the limit, counted for the endpoint each
  limit names, and each request at least SHARED_HOST_SECONDS after the key's last one
  finished. The host then gets at most at_once requests at the same time, started at
  least MIN_SECONDS_BETWEEN_REQUESTS apart. Any retry, wait the server asks for or
  refusal puts every key on the host back to its gap, one request at a time, for the
  rest of the run (ADR 0003, amended): the next request waits for those already on
  their way, a request that was waiting for its turn waits again, and each key's
  allowance still counts the requests it sent close together before. Where the owner
  has also recorded slow_only_refused_key (15 November 2026), an HTTP 429 that names no
  wait puts only the key that got it back to its gap, and the others keep their
  allowance.
- Retries connection errors, timeouts, HTTP 429 and HTTP 5xx with exponential backoff,
  and says so in the run's logged problems, with what the server answered. A server gets
  60 seconds to answer, or the operator file's answer_timeout_seconds.
- Honours every Retry-After header, in seconds or as an HTTP date, on any attempt and
  on any answer, retried or not. One that cannot be read is treated as a long wait. If
  the wait is longer than this project waits, nothing more is sent to that host until
  it has passed.
- Reads rate limit headers (RateLimit, RateLimit-*, X-RateLimit-*). When a server says no
  requests are left, nothing more is sent to that host until its reset time; a refusal
  with a reset time but no Retry-After waits for the reset (ADR 0018).
- Treats HTTP 403 part-way through a run, from a host that has already answered, as the
  server's limit rather than a block: it waits a cool-down (the server's own wait if it
  gives one), widens the gap to that host for the rest of the run and tries again, at
  most twice per request (ADR 0018). A 403 to the first request to a host is not retried.
- Adds the operator's key from the environment variable named by `auth.secret_name`,
  and only ever sends it over https. Keys never appear in URLs this module returns, logs
  or raises, and `PoliteClient.redact` removes the key from anything a server sends back.
- For an operator whose auth method is basic, sends the username and password (from the
  variables named by `auth.username_secret_name` and `auth.secret_name`) in an
  'Authorization: Basic' header, and removes both, and their encoded form, from anything
  shown.
- For an operator whose auth method is client_credentials, `PoliteClient.request_token`
  posts the client id and secret (from the variables named by `auth.client_id_secret_name`
  and `auth.secret_name`) to `auth.token_url` and sends the access token it gets back with
  every later request. The token request keeps the same gap and retries, and the id,
  secret and token are all removed from anything shown.
- Does not follow redirects, so a key can never be sent on to another site.
- Sends an operator's requests through the project's relay when the operator file
  records that decision and the relay's address and token are set in the environment.
  The relay gets the same request path and User-Agent; gaps, retries and every message
  still refer to the operator's own host and URLs. Only feeds with no key are relayed.
- Reads a feed past one expired TLS certificate only when the operator file records that
  decision (expired_certificate, ADR 0021). The chain and host name are still checked;
  only the dates are not, and a response is used only if the server presented exactly
  that certificate or one in date today. Only feeds with no key.

Timers live in memory, so they cover one run of the program. Runs that use the same host
must not be started in parallel. Within one run, pipeline.run fetches operators on
different hosts at the same time, but never two operators that share a host
(`operator_hosts`), except operators whose limits the owner reads per key, which this
module keeps within their limits as above (pipeline.run.takes_turns).
"""

import base64
import hashlib
import os
import re
import ssl
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urlsplit, urlunsplit

import httpx

from pipeline.project import NAME, REPOSITORY_URL, VERSION
from schema.operator import (
    LIMIT_MARGIN_SECONDS,
    MIN_SECONDS_BETWEEN_REQUESTS,
    Endpoint,
    ExpiredCertificate,
    OperatorConfig,
    is_credential_param,
)

USER_AGENT = f"{NAME}/{VERSION} (+{REPOSITORY_URL})"
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_WAIT_SECONDS = 600
# Between any two requests to a host whose operators' limits the owner reads per key
# (limits_per_key): the project floor plus the margin, whichever key each request uses.
SHARED_HOST_SECONDS = MIN_SECONDS_BETWEEN_REQUESTS + LIMIT_MARGIN_SECONDS
UNREADABLE_RETRY_AFTER_SECONDS = 3600
# A refusal (HTTP 403) part-way through a run: wait this long when the server does not say,
# then go on with the gap to that host this many times wider (ADR 0018).
REFUSAL_STATUS = 403
REFUSAL_COOL_DOWN_SECONDS = 300
REFUSAL_SLOW_DOWN = 1.5
MAX_REFUSAL_RETRIES = 2
# A reset time this large is a Unix time, not a number of seconds.
EPOCH_THRESHOLD = 1_000_000_000
REDACTED = "REDACTED"


class FeedError(Exception):
    """A feed could not be fetched, or did not return valid data.

    partial, when set, holds what one module fetched before the error
    (adapters.ocpi_221.client.ModuleFetch); modules, when set, every module so far.
    """

    partial = None
    modules: dict | None = None


def redact_url(url: str) -> str:
    """Replace the value of any credential-like query parameter with REDACTED."""
    parts = urlsplit(url)
    query = [
        (name, "REDACTED" if is_credential_param(name) else value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit(parts._replace(query=urlencode(query, safe=":")))


def with_params(url: str, params: dict[str, str]) -> str:
    """Return url with each of `params` set, replacing any existing value."""
    parts = urlsplit(url)
    query = [
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if name not in params
    ]
    query.extend(params.items())
    return urlunsplit(parts._replace(query=urlencode(query, safe=":")))


def secret_value(config: OperatorConfig, key: str | None = None) -> str | None:
    """The operator's key, or None if the feed needs no key.

    The key comes from the environment variable named by auth.secret_name, unless `key` is
    given. Only fixture replays and tests pass `key`, with a made-up value.
    """
    auth = config.auth
    if auth.method == "none":
        return None
    # A basic method's header is always Authorization, so it has no name.
    named = auth.method == "basic" or auth.name not in (None, "unknown")
    if auth.method == "unknown" or not named or not auth.secret_name:
        raise FeedError(f"{config.id}: auth details are not known yet")
    value = key or os.environ.get(auth.secret_name)
    if not value:
        raise FeedError(
            f"{config.id}: the environment variable {auth.secret_name} is not set. "
            "In GitHub Actions, add it as a repository secret with that name."
        )
    return value


def client_id_value(config: OperatorConfig, key: str | None = None) -> str | None:
    """The client id for an operator whose auth method is client_credentials, else None.

    Read from the environment variable named by auth.client_id_secret_name, unless `key` is
    given (fixture replays and tests only).
    """
    name = config.auth.client_id_secret_name
    if config.auth.method != "client_credentials" or not name:
        return None
    value = key or os.environ.get(name)
    if not value:
        raise FeedError(
            f"{config.id}: the environment variable {name} is not set. "
            "In GitHub Actions, add it as a repository secret with that name."
        )
    return value


def username_value(config: OperatorConfig, key: str | None = None) -> str | None:
    """The username for an operator whose auth method is basic, else None.

    Read from the environment variable named by auth.username_secret_name, unless `key` is
    given (fixture replays and tests only).
    """
    name = config.auth.username_secret_name
    if config.auth.method != "basic" or not name:
        return None
    value = key or os.environ.get(name)
    if not value:
        raise FeedError(
            f"{config.id}: the environment variable {name} is not set. "
            "In GitHub Actions, add it as a repository secret with that name."
        )
    return value


def basic_credentials(username: str, password: str) -> str:
    """The value of an 'Authorization: Basic' header (RFC 7617), from UTF-8 text."""
    pair = f"{username}:{password}".encode()
    return base64.b64encode(pair).decode("ascii")


def credentials_for(
    config: OperatorConfig, key: str | None = None
) -> tuple[dict[str, str], dict[str, str]]:
    """Headers and query parameters that carry the operator's key.

    None for client_credentials: its header carries an access token, added once
    PoliteClient.request_token has one.
    """
    value = secret_value(config, key)
    # client_credentials and ocpi_handshake send a token received during the run instead.
    if value is None or config.auth.method in ("client_credentials", "ocpi_handshake"):
        return {}, {}
    auth = config.auth
    if auth.method == "basic":
        username = username_value(config, key)
        return {"Authorization": f"Basic {basic_credentials(username, value)}"}, {}
    if auth.method == "header":
        return {auth.name: f"{auth.scheme} {value}" if auth.scheme else value}, {}
    return {}, {auth.name: value}


def scrub(value: object, secrets: Iterable[str]) -> object:
    """value with every secret, as sent or URL-encoded, replaced by REDACTED.

    Works through strings, lists and dict keys and values, so a whole response body can be
    cleaned before it is saved or shown.
    """
    forms = sorted(
        {
            form
            for secret in secrets
            if secret
            for form in (secret, quote(secret, safe=""), quote_plus(secret))
        },
        key=len,
        reverse=True,
    )
    if not forms:
        return value

    def clean(item: object) -> object:
        if isinstance(item, str):
            for form in forms:
                item = item.replace(form, REDACTED)
            return item
        if isinstance(item, list):
            return [clean(part) for part in item]
        if isinstance(item, dict):
            return {clean(key): clean(part) for key, part in item.items()}
        return item

    return clean(value)


def retry_after_seconds(response: httpx.Response, now: datetime) -> float | None:
    """Seconds the server asked this project to wait, or None if it did not say.

    RFC 9110 allows a whole number of seconds or an HTTP date. A value that cannot be
    read is treated as a long wait, never as no wait.
    """
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value):
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return float(UNREADABLE_RETRY_AFTER_SECONDS)
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - now).total_seconds())


def _header_number(value: str | None) -> float | None:
    if value is None:
        return None
    value = value.strip()
    return float(value) if re.fullmatch(r"[0-9]+(\.[0-9]+)?", value) else None


def _structured_param(value: str, names: tuple[str, ...]) -> float | None:
    for name in names:
        match = re.search(rf"(?:^|[,;\s]){name}=([0-9]+)", value)
        if match:
            return float(match.group(1))
    return None


def rate_limit_state(response: httpx.Response, now: datetime) -> tuple[float | None, float | None]:
    """(requests remaining, seconds until the allowance resets), each None if not stated.

    Reads the IETF RateLimit header in both draft forms ("remaining=0, reset=30" and
    '"default";r=0;t=30') and the common RateLimit-*, X-RateLimit-* and X-Rate-Limit-*
    headers. A reset given as a Unix time is turned into seconds from now.
    """
    headers = response.headers
    remaining = reset = None
    structured = headers.get("RateLimit")
    if structured:
        remaining = _structured_param(structured, ("remaining", "r"))
        reset = _structured_param(structured, ("reset", "t"))
    for prefix in ("RateLimit-", "X-RateLimit-", "X-Rate-Limit-"):
        if remaining is None:
            remaining = _header_number(headers.get(prefix + "Remaining"))
        if reset is None:
            reset = _header_number(headers.get(prefix + "Reset"))
    if reset is not None and reset >= EPOCH_THRESHOLD:
        reset = max(0.0, reset - now.timestamp())
    return remaining, reset


def server_hint(response: httpx.Response) -> str:
    """A short note on who answered, for error messages: the Server header, where a
    redirect points (never followed, so a key is never sent on) and any limits."""
    parts = []
    server = re.sub(r"[^A-Za-z0-9 ./_()-]", "", response.headers.get("Server", ""))[:40]
    if server.strip():
        parts.append(f"server {server.strip()}")
    if response.is_redirect:
        target = redact_url(response.headers["Location"])
        parts.append("redirect to " + re.sub(r"[^A-Za-z0-9:/?&=%._~+-]", "", target)[:120])
    names = sorted(name for name in response.headers if "ratelimit" in name.replace("-", ""))
    if names:
        parts.append("rate limit headers " + ", ".join(names))
    return f" ({'; '.join(parts)})" if parts else ""


@dataclass
class HostTimer:
    """When the last request to one host finished, and the earliest the next may start.

    slow_down widens the gap after the host refused a request part-way through a run;
    answered says the host has answered at least once in this run. turn is held from the
    wait before a request until its answer has been read, so clients that share the
    timer from different threads send one request at a time.

    For limits read as an allowance (limits_as_allowance): finished keeps, for a key, when
    each request finished and the endpoint it was for; started_at is when the host's last
    request was sent; slots, made on first use, limits the requests at the same time; and
    spaced says something went wrong at the host, so every key is back to its gap and turn
    is held for each whole request again; on a key's own timer, it says that key alone is
    back to its gap (slow_only_refused_key). in_flight counts the requests on their way to
    the host, and idle is notified as each one ends, so that the first request sent one
    at a time again can wait for those sent before it.
    """

    last_finished_at: float | None = None
    not_before: float | None = None
    slow_down: float = 1.0
    answered: bool = False
    turn: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)
    finished: list[tuple[float, str | None]] = field(
        default_factory=list, repr=False, compare=False
    )
    started_at: float | None = None
    spaced: bool = False
    slots: threading.BoundedSemaphore | None = field(default=None, repr=False, compare=False)
    in_flight: int = 0
    idle: threading.Condition = field(
        default_factory=threading.Condition, repr=False, compare=False
    )

    def hold_until(self, moment: float) -> None:
        self.not_before = moment if self.not_before is None else max(self.not_before, moment)


_HOST_TIMERS: dict[str, HostTimer] = {}
_HOST_TIMERS_LOCK = threading.Lock()


def host_timer(url: str, key_name: str | None = None) -> HostTimer:
    """The timer for url's host, or for one key on it when key_name (a secret's name) is
    given, for an operator whose limits the owner reads per key."""
    host = urlsplit(url).netloc.lower()
    with _HOST_TIMERS_LOCK:
        return _HOST_TIMERS.setdefault(f"{host} {key_name}" if key_name else host, HostTimer())


def host_slots(timer: HostTimer, at_once: int) -> threading.BoundedSemaphore:
    """The host's limit on requests at the same time, made the first time it is needed."""
    with _HOST_TIMERS_LOCK:
        if timer.slots is None:
            timer.slots = threading.BoundedSemaphore(at_once)
        return timer.slots


def counts_towards(limited: str, endpoint: str | None) -> bool:
    """Whether a request to endpoint counts towards a limit on `limited` ('all' or one
    endpoint). A request whose endpoint is not known counts towards every limit."""
    return limited == "all" or endpoint is None or limited == endpoint


def reset_host_timers() -> None:
    """Forget every timer. Tests call this because each test has its own fake clock."""
    with _HOST_TIMERS_LOCK:
        _HOST_TIMERS.clear()


# Stands for the project's relay in operator_hosts: relayed operators all go through the
# one relay Worker, so they are treated as sharing a host and fetched one at a time.
RELAY_HOST = "relay"
# Stands for an operator read through a handshake (OCPI_HANDSHAKE_HOST + its id): its
# addresses are known only once the handshake Worker hands them over during the run.
OCPI_HANDSHAKE_HOST = "handshake:"


def operator_hosts(config: OperatorConfig) -> frozenset[str]:
    """Every host this operator's requests can reach: its feed URLs, token URL and relay.

    Paging never leaves an endpoint's host (adapters.ocpi_221.client). An operator with no
    known host gets the empty name, so all such operators count as sharing one host.
    """
    urls = config.feed_urls()
    if config.auth.token_url:
        urls.append(config.auth.token_url)
    hosts = {urlsplit(url).netloc.lower() for url in urls if url != "unknown"}
    if config.relay is not None:
        hosts.add(RELAY_HOST)
    if config.ocpi_handshake is not None:
        hosts.add(OCPI_HANDSHAKE_HOST + config.id)
    return frozenset(hosts or {""})


RELAY_TOKEN_HEADER = "X-Relay-Token"
# The handshake Worker's route that hands the daily run the operator's token and addresses,
# and the header that carries the pull token (ocpi/worker.js, ADR 0025).
HANDOUT_PATH = "/oevm/connection"
PULL_TOKEN_HEADER = "X-Pull-Token"
HANDSHAKE_IN_PROGRESS = 409
TOKEN_ENCODINGS = frozenset({"base64", "plain"})


@dataclass(frozen=True)
class Handout:
    """What the handshake Worker handed over: the operator's token, the form it is sent in,
    and the addresses of the operator's locations and tariffs modules."""

    token: str
    encoding: str
    locations_url: str
    tariffs_url: str

    @property
    def sent_form(self) -> str:
        """The token as sent after the scheme: Base64 encoded, as OCPI 2.2.1 asks, unless
        the handshake found that the operator takes it plain."""
        if self.encoding == "plain":
            return self.token
        return base64.b64encode(self.token.encode("utf-8")).decode("ascii")


def handout_from(body: object, operator_id: str) -> Handout:
    """The handout in the Worker's answer. Raises FeedError, naming no value, when the
    connection is not registered or a field is missing or not usable."""
    if not isinstance(body, dict):
        raise FeedError(f"{operator_id}: the handshake Worker's answer is not a JSON object")
    state = body.get("state")
    if state != "registered":
        shown = state if state in ("unregistered", "ended") else "not registered"
        raise FeedError(
            f"{operator_id}: the handshake Worker says the connection is {shown}, so there is "
            "no token to read the operator with"
        )
    token, encoding = body.get("token"), body.get("token_encoding")
    locations, tariffs = body.get("locations_url"), body.get("tariffs_url")
    if not isinstance(token, str) or not token.strip():
        raise FeedError(f"{operator_id}: the handshake Worker handed over no token")
    if encoding not in TOKEN_ENCODINGS:
        raise FeedError(f"{operator_id}: the handshake Worker gave no usable token form")
    for name, url in (("locations_url", locations), ("tariffs_url", tariffs)):
        if not isinstance(url, str) or urlsplit(url).scheme != "https" or not urlsplit(url).netloc:
            raise FeedError(f"{operator_id}: the handshake gave no https {name}")
    return Handout(token=token, encoding=encoding, locations_url=locations, tariffs_url=tariffs)


@dataclass(frozen=True)
class RelayRoute:
    """Where an operator's requests go when they are relayed."""

    base: str
    prefix: str
    token: str
    hosts: frozenset[str]

    def url(self, url: str) -> str:
        """The relay address for an operator URL: same path and query, under the prefix."""
        parts = urlsplit(url)
        return urlunsplit(
            urlsplit(self.base)._replace(
                path=self.base_path + self.prefix + parts.path, query=parts.query
            )
        )

    @property
    def base_path(self) -> str:
        return urlsplit(self.base).path.rstrip("/")


def relay_route(config: OperatorConfig) -> RelayRoute | None:
    """The relay to use for this operator, or None to request its feed directly.

    Relayed only when the operator file records the owner's decision and both the relay's
    address and token are set; one without the other is a mistake worth stopping for.
    """
    relay = config.relay
    if relay is None:
        return None
    base = os.environ.get(relay.url_variable, "").strip()
    token = os.environ.get(relay.secret_name, "").strip()
    if not base and not token:
        return None
    if not base or not token:
        missing = relay.url_variable if not base else relay.secret_name
        raise FeedError(f"{config.id}: the relay needs {missing} as well")
    if urlsplit(base).scheme != "https" or not urlsplit(base).netloc:
        raise FeedError(f"{config.id}: {relay.url_variable} must be an https address")
    hosts = frozenset(urlsplit(url).netloc.lower() for url in config.feed_urls())
    return RelayRoute(base=base, prefix=relay.path_prefix, token=token, hosts=hosts)


# OpenSSL's X509_V_FLAG_NO_CHECK_TIME: check a certificate chain without checking dates.
# Python's ssl module has no name for it but passes the flag on to OpenSSL as given.
NO_CHECK_TIME = 0x200000


def expired_certificate_context() -> ssl.SSLContext:
    """httpx's usual TLS settings, except that certificate dates are not checked.

    The chain must still lead to a trusted authority and the certificate must still name
    the host. Only for an operator whose file records expired_certificate; the client then
    checks which certificate the server presented (certificate_problem).
    """
    context = httpx.create_ssl_context()
    context.verify_flags |= NO_CHECK_TIME
    if context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname:
        raise FeedError("TLS checks are not on; refusing to relax only the dates")
    return context


def certificate_fingerprint(der: bytes) -> str:
    """SHA-256 fingerprint of a DER certificate, as '49:82:...' in capitals."""
    digest = hashlib.sha256(der).hexdigest().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def certificate_problem(
    der: bytes | None, details: dict, decision: ExpiredCertificate, now: datetime
) -> tuple[str | None, bool]:
    """(problem, renewed) for the certificate a server presented, under the owner's
    decision to accept one expired certificate.

    problem is None when the response may be used: the certificate is exactly the one the
    decision names, or it is in date now (then renewed is True, and the decision can be
    removed). details is the certificate as Python's ssl module decodes it.
    """
    if not der:
        return "the server presented no certificate", False
    fingerprint = certificate_fingerprint(der)
    if fingerprint == decision.sha256:
        return None, False
    try:
        starts = ssl.cert_time_to_seconds(details["notBefore"])
        ends = ssl.cert_time_to_seconds(details["notAfter"])
    except (KeyError, TypeError, ValueError):
        return f"certificate {fingerprint} has no readable dates", False
    if starts <= now.timestamp() <= ends:
        return None, True
    return (
        f"certificate {fingerprint} is not in date and is not the one the operator file accepts",
        False,
    )


def _place(url: str) -> str:
    """url's host and path, to tell which endpoint a request is for."""
    parts = urlsplit(url)
    return parts.netloc.lower() + parts.path


def required_gap(config: OperatorConfig) -> float:
    """The gap the client keeps: never less than the floor or what any limit needs."""
    rate = config.rate_limit
    return max(
        MIN_SECONDS_BETWEEN_REQUESTS,
        rate.min_seconds_between_requests,
        *(limit.min_interval + LIMIT_MARGIN_SECONDS for limit in rate.limits),
    )


class PoliteClient:
    """Requests to one operator, spaced out and retried. Use as a context manager."""

    def __init__(
        self,
        config: OperatorConfig,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        max_retries: int = 3,
        backoff_seconds: float = 5.0,
        key: str | None = None,
        notice: Callable[[str], None] = lambda _text: None,
    ):
        headers, self._auth_params = credentials_for(config, key)
        secret = secret_value(config, key)
        client_id = client_id_value(config, key)
        username = username_value(config, key)
        self._auth = config.auth
        self._client_credentials = (client_id, secret) if client_id else None
        self._relay = relay_route(config)
        self._secrets = tuple(
            value
            for value in (
                client_id,
                username,
                secret,
                # The header's encoded form, in case a server echoes the request back.
                basic_credentials(username, secret) if username and secret else None,
                self._relay.token if self._relay else None,
            )
            if value
        )
        # The owner's decision to read past one expired certificate (ADR 0021). The
        # validator keeps every URL of such an operator on that one host.
        self._expired_certificate = config.expired_certificate
        self._own_transport = transport is None
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept": "application/json", **headers},
            timeout=httpx.Timeout(60.0, read=config.answer_timeout_seconds),
            transport=transport,
            follow_redirects=False,
            verify=(
                expired_certificate_context() if self._expired_certificate is not None else True
            ),
        )
        self.min_interval = required_gap(config)
        # The owner's decision to read the limits per key: the gap is kept for this key.
        self._key_name = (
            config.auth.secret_name
            if config.limits_per_key is not None and config.auth.method != "none"
            else None
        )
        # The owner's decision to read them as an allowance for the key: for each published
        # limit, its endpoint, the requests allowed (one fewer than the limit, as the
        # margin) and the period they are counted over (the limit's, plus the margin).
        self._allowance = config.limits_as_allowance if self._key_name else None
        # And the owner's decision that an HTTP 429 naming no wait slows only this key.
        self._key_only = self._allowance.slow_only_refused_key if self._allowance else None
        self._allowances = [
            (limit.endpoint, max(1, limit.requests - 1), limit.per_seconds + LIMIT_MARGIN_SECONDS)
            for limit in (config.rate_limit.limits if self._allowance else ())
        ]
        self._endpoints = sorted(
            (
                (_place(endpoint.url), kind)
                for kind, endpoint in config.endpoints.items()
                if endpoint.url != "unknown"
            ),
            key=lambda pair: len(pair[0]),
            reverse=True,
        )
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self._sleep = sleep
        self._clock = clock
        self._wall_clock = wall_clock
        self.requests_made = 0
        # OCPI 2.2.1 request ID headers, sent once the operator's own OCPI token is in use.
        self._request_ids = False
        self._notice = notice
        # What the client did about refusals and limits, for the run's logged problems.
        self.events: list[str] = []

    def __enter__(self) -> "PoliteClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._client.close()

    def describe(self, url: str) -> str:
        """url for messages: credentials removed, and marked when it goes through the relay."""
        relayed = self._relay is not None and urlsplit(url).netloc.lower() in self._relay.hosts
        return redact_url(url) + (" (through the relay)" if relayed else "")

    def redact(self, value: object) -> object:
        """value with this operator's key removed, wherever a server may have echoed it."""
        return scrub(value, self._secrets)

    def _refuse_if_held(self, timer: HostTimer, url: str) -> None:
        if timer.not_before is None:
            return
        wait = timer.not_before - self._clock()
        if wait > MAX_RETRY_WAIT_SECONDS:
            raise FeedError(
                f"not requesting {redact_url(url)}: the server asked this project to wait "
                f"another {wait:g} s, longer than it waits ({MAX_RETRY_WAIT_SECONDS} s); "
                "try later"
            )

    def _spaced(self, host: HostTimer | None) -> bool:
        """Whether this client keeps its gap: always, unless the owner reads its limits as
        an allowance and nothing has gone wrong at the host in this run."""
        return self._allowance is None or host is None or host.spaced

    def _endpoint_of(self, url: str) -> str | None:
        """The operator file's endpoint that url belongs to, or None if it is none of them."""
        place = _place(url)
        return next((kind for prefix, kind in self._endpoints if place.startswith(prefix)), None)

    def _allowance_ready(self, timer: HostTimer, endpoint: str | None) -> float:
        """When a request to endpoint keeps within every limit's allowance for this key."""
        ready = 0.0
        for limited, allowed, period in self._allowances:
            if not counts_towards(limited, endpoint):
                continue
            times = [at for at, kind in timer.finished if counts_towards(limited, kind)]
            if len(times) >= allowed:
                ready = max(ready, times[-allowed] + period)
        return ready

    def _ready_at(
        self,
        timer: HostTimer,
        host: HostTimer | None,
        *,
        at_host: bool,
        endpoint: str | None,
    ) -> float:
        """The earliest this client's next request may start, as things stand now."""
        spaced = self._spaced(host)
        ready = float("-inf")
        if timer.last_finished_at is not None:
            # A key on its own back to its gap keeps it, though the host's are not.
            key_spaced = spaced or (self._allowance is not None and timer.spaced)
            gap = self.min_interval * timer.slow_down if key_spaced else SHARED_HOST_SECONDS
            ready = max(ready, timer.last_finished_at + gap)
        if self._allowances:
            # Kept once the key is back to its gap too: the requests it sent close
            # together before still count towards each limit's period.
            ready = max(ready, self._allowance_ready(timer, endpoint))
        if timer.not_before is not None:
            ready = max(ready, timer.not_before)
        if host is not None and at_host:
            if spaced and host.last_finished_at is not None:
                ready = max(ready, host.last_finished_at + SHARED_HOST_SECONDS)
            if self._allowance is not None and host.started_at is not None:
                ready = max(ready, host.started_at + MIN_SECONDS_BETWEEN_REQUESTS)
            if host.not_before is not None:
                ready = max(ready, host.not_before)
        return ready

    def _wait_turn(
        self,
        timer: HostTimer,
        host: HostTimer | None,
        url: str,
        *,
        at_host: bool = True,
        endpoint: str | None = None,
    ) -> None:
        """Wait for this client's gap or allowance, and with a per-key timer at_host also
        for the host's turn.

        It looks again after each wait: the answer to another key's request may have asked
        for a longer one meanwhile, or put every key back to its gap. A wait longer than
        this project waits stops the request instead.
        """
        waited_to = self._clock()
        while True:
            for each in (timer,) if host is None else (timer, host):
                self._refuse_if_held(each, url)
            ready = self._ready_at(timer, host, at_host=at_host, endpoint=endpoint)
            if ready <= waited_to:
                return
            self._sleep(ready - waited_to)
            waited_to = ready

    @staticmethod
    def _wait_for_others(host: HostTimer) -> bool:
        """Wait until no request is on its way to the host. True if there was one.

        Called with the host's turn held, so no other request can start meanwhile."""
        with host.idle:
            if not host.in_flight:
                return False
            while host.in_flight:
                host.idle.wait()
            return True

    @staticmethod
    def _landed(host: HostTimer) -> None:
        with host.idle:
            host.in_flight -= 1
            host.idle.notify_all()

    def _note(self, event: str) -> None:
        """Keep what the client did for the run's logged problems, and say it now."""
        self.events.append(event)
        self._notice(event)

    def _end_allowance(self, host: HostTimer | None, why: str) -> None:
        """Something went wrong at a host whose keys read their limits as an allowance:
        every key on it is back to its gap, one request at a time, for the rest of the
        run. Said once, by the client that saw it."""
        if host is None or self._allowance is None:
            return
        with host.idle:
            first, host.spaced = not host.spaced, True
        if first:
            self._note(
                f"{why}, so every key on that host is back to its gap ({self.min_interval:g} s "
                "for this one), one request at a time, for the rest of this run"
            )

    def _only_this_key(
        self,
        host: HostTimer | None,
        status: int,
        retry_after: float | None,
        remaining: float | None,
        reset: float | None,
    ) -> bool:
        """Whether an answer is an HTTP 429 that names no wait, at a host whose keys still
        read their limits as an allowance, where the owner decided it slows only its key."""
        return (
            self._key_only is not None
            and host is not None
            and not host.spaced
            and status == 429
            and retry_after is None
            and reset is None
            and remaining != 0
        )

    def _slow_key(self, timer: HostTimer, why: str) -> None:
        """An HTTP 429 that names no wait, by the owner's slow_only_refused_key decision:
        this key alone is back to its gap for the rest of the run. Said once."""
        with timer.idle:
            first, timer.spaced = not timer.spaced, True
        if first:
            decided = self._key_only.decided
            self._note(
                f"{why}, so this key alone is back to its gap ({self.min_interval:g} s) for "
                "the rest of this run, and the other keys on that host keep their allowance "
                f"(the owner's decision of {decided.day} {decided:%B %Y})"
            )

    def _check_certificate(self, response: httpx.Response, url: str) -> None:
        """Stop unless the server presented the one expired certificate the operator file
        accepts, or one in date today. Called before the body is read."""
        decision = self._expired_certificate
        stream = response.extensions.get("network_stream")
        if stream is None and not self._own_transport:
            return  # a recorded or test response: there was no TLS connection
        tls = stream.get_extra_info("ssl_object") if stream is not None else None
        if tls is None:
            raise FeedError(f"could not read the TLS certificate for {redact_url(url)}")
        problem, renewed = certificate_problem(
            tls.getpeercert(True), tls.getpeercert() or {}, decision, self._wall_clock()
        )
        if problem is not None:
            raise FeedError(f"{redact_url(url)}: {problem}; not using the response")
        if renewed:
            event = (
                f"{decision.host} now presents a certificate that is in date; the "
                "expired_certificate decision in the operator file can be removed"
            )
            if event not in self.events:
                self.events.append(event)
                self._notice(event)

    def _send(self, method: str, url: str, headers: dict[str, str], body: object) -> httpx.Response:
        if self._request_ids:
            # OCPI 2.2.1 section 4.1.1: a new request ID for every request, and a
            # correlation ID; a plain GET starts its own chain, so the two are the same.
            request_id = str(uuid.uuid4())
            headers = {**headers, "X-Request-ID": request_id, "X-Correlation-ID": request_id}
        if self._expired_certificate is None:
            return self._client.request(method, url, headers=headers, json=body)
        with self._client.stream(method, url, headers=headers, json=body) as response:
            self._check_certificate(response, url)
            response.read()
        return response

    def get(self, url: str, *, return_at_once: frozenset[int] = frozenset()) -> httpx.Response:
        """GET url, retrying temporary failures. Raises FeedError when retries run out.

        An answer whose status is in return_at_once is returned without retrying, for an
        adapter that handles that error itself.
        """
        return self._request("GET", url, return_at_once=return_at_once)

    def post_json(
        self, url: str, body: object, *, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        """POST body as JSON to url, retrying temporary failures as get() does. Only for a
        read that takes its question in the body, such as the actions behind Believ's
        public map (ADR 0041); it never sends a key."""
        if self._secrets:
            raise FeedError(f"not posting to {redact_url(url)} from a client that holds a key")
        return self._request("POST", url, body=body, headers=headers)

    def connect_handshake(self, config: OperatorConfig) -> OperatorConfig:
        """Ask the handshake Worker for the operator's token and addresses (ADR 0025).

        One GET to the Worker's handout route with the pull token. The operator's token is
        then sent, after auth.scheme, in the header auth.name with every later request,
        with OCPI 2.2.1 request ID headers, and is removed in both its forms from anything
        redacted. Returns config with the handed-over addresses as its endpoints, for this
        run only; nothing is written back. Raises FeedError when there is no usable handout.
        """
        decision = config.ocpi_handshake
        if decision is None or config.auth.method != "ocpi_handshake":
            raise FeedError(f"{config.id}: this operator is not read through a handshake")
        base = os.environ.get(decision.url_variable, "").strip().rstrip("/")
        if not base:
            raise FeedError(
                f"{config.id}: the environment variable {decision.url_variable} is not set. "
                "In GitHub Actions, add it as a repository secret with that name."
            )
        if urlsplit(base).scheme != "https" or not urlsplit(base).netloc:
            raise FeedError(f"{config.id}: {decision.url_variable} must be an https address")
        # The Worker answers at the root of its host, so a secret copied with a path (such as
        # the /ocpi/versions address given to the operator) still reaches the handout.
        base = f"https://{urlsplit(base).netloc}"
        pull_token = secret_value(config)
        # The Worker's address is a secret too: keep it out of every message.
        self._secrets = (*self._secrets, base, urlsplit(base).netloc)
        response = self._request(
            "GET",
            base + HANDOUT_PATH,
            headers={PULL_TOKEN_HEADER: pull_token},
            return_at_once=frozenset({REFUSAL_STATUS, HANDSHAKE_IN_PROGRESS}),
            shown="the handshake Worker",
        )
        status = response.status_code
        if status == REFUSAL_STATUS:
            raise FeedError(
                f"{config.id}: the handshake Worker refused the pull token "
                f"({config.auth.secret_name})"
            )
        if status == HANDSHAKE_IN_PROGRESS:
            raise FeedError(
                f"{config.id}: the operator is part-way through a handshake with the Worker; "
                "its data is read on the next run"
            )
        if status != 200:
            raise FeedError(f"{config.id}: the handshake Worker answered HTTP {status}")
        try:
            body = response.json()
        except ValueError:
            body = None
        handout = handout_from(body, config.id)
        self._secrets = (*self._secrets, handout.token, handout.sent_form)
        scheme = config.auth.scheme
        form = handout.sent_form
        self._client.headers[config.auth.name] = f"{scheme} {form}" if scheme else form
        self._request_ids = True
        endpoints = {
            "locations": Endpoint(
                url=handout.locations_url,
                status="documented",
                note="From the operator's latest credentials handshake.",
            ),
            "tariffs": Endpoint(
                url=handout.tariffs_url,
                status="documented",
                note="From the operator's latest credentials handshake.",
            ),
        }
        self._endpoints = sorted(
            ((_place(endpoint.url), kind) for kind, endpoint in endpoints.items()),
            key=lambda pair: len(pair[0]),
            reverse=True,
        )
        return config.model_copy(update={"endpoints": endpoints})

    def request_token(self, *, id_field: str, secret_field: str, token_field: str) -> None:
        """Exchange the client id and secret for an access token (client_credentials).

        POSTs {id_field: id, secret_field: secret} as JSON to auth.token_url and sends the
        reply's token_field, after auth.scheme, in the header auth.name with every later
        request. Raises FeedError if there is no token.
        """
        if self._client_credentials is None or not self._auth.token_url:
            raise FeedError("this operator's auth method is not client_credentials")
        url = self._auth.token_url
        client_id, secret = self._client_credentials
        response = self._request("POST", url, body={id_field: client_id, secret_field: secret})
        if response.status_code not in (200, 201):
            raise FeedError(
                f"the token request to {redact_url(url)} answered HTTP {response.status_code}"
            )
        try:
            token = response.json().get(token_field)
        except (AttributeError, ValueError):
            token = None
        if not isinstance(token, str) or not token.strip():
            raise FeedError(f"the token request to {redact_url(url)} returned no {token_field}")
        self._secrets = (*self._secrets, token)
        scheme = self._auth.scheme
        self._client.headers[self._auth.name] = f"{scheme} {token}" if scheme else token

    def _request(
        self,
        method: str,
        url: str,
        *,
        body: object = None,
        return_at_once: frozenset[int] = frozenset(),
        headers: dict[str, str] | None = None,
        shown: str | None = None,
    ) -> httpx.Response:
        if self._secrets and urlsplit(url).scheme != "https":
            raise FeedError(f"not sending a key over plain http: {redact_url(url)}")
        timer = host_timer(url, self._key_name)
        # With a per-key timer, the host's own timer keeps one request at a time to the
        # host, SHARED_HOST_SECONDS apart, and every wait the server asks for.
        host = host_timer(url) if self._key_name else None
        timers = (timer,) if host is None else (timer, host)
        endpoint = self._endpoint_of(url) if self._allowance is not None else None

        def hold_until(moment: float) -> None:
            for each in timers:
                each.hold_until(moment)

        request_url = with_params(url, self._auth_params) if self._auth_params else url
        relayed = self._relay is not None and urlsplit(url).netloc.lower() in self._relay.hosts
        headers = dict(headers or {})
        if relayed:
            request_url = self._relay.url(request_url)
            headers[RELAY_TOKEN_HEADER] = self._relay.token
        shown = shown or redact_url(url) + (" (through the relay)" if relayed else "")
        attempt = refusals = 0
        while True:
            key_only = False
            if host is not None:
                # This key's own gap or allowance first, so a key that is waiting never
                # holds the host.
                self._wait_turn(timer, host, url, at_host=False, endpoint=endpoint)
            with ExitStack() as turn:
                if host is None:
                    self._wait_turn(timer, None, url)
                else:
                    if self._allowance is not None:
                        turn.enter_context(host_slots(host, self._allowance.at_once))
                    # The host's turn, for clients of keys on one host fetched at the same
                    # time: held until the answer, and any wait it asks for, has been
                    # recorded. Read as an allowance, only while the request starts,
                    # unless something has gone wrong at the host: then it is held for the
                    # whole request again, once those already on their way have ended.
                    with ExitStack() as start:
                        start.enter_context(host.turn)
                        while True:
                            self._wait_turn(timer, host, url, endpoint=endpoint)
                            whole = self._spaced(host)
                            if not (whole and self._wait_for_others(host)):
                                break
                        host.started_at = self._clock()
                        with host.idle:
                            host.in_flight += 1
                        if whole:
                            turn.enter_context(start.pop_all())
                        turn.callback(self._landed, host)
                self.requests_made += 1
                response = None
                try:
                    response = self._send(method, request_url, headers, body)
                except httpx.TransportError as exc:
                    problem, retry_after = type(exc).__name__, None
                finally:
                    timer.last_finished_at = self._clock()
                    if self._allowance is not None:
                        timer.finished.append((timer.last_finished_at, endpoint))
                    if host is not None:
                        host.last_finished_at = timer.last_finished_at
                now = timer.last_finished_at
                if response is None:
                    self._end_allowance(host, f"{shown} could not be reached ({problem})")
                else:
                    wall = self._wall_clock()
                    remaining, reset = rate_limit_state(response, wall)
                    if remaining == 0 and reset is not None:
                        hold_until(now + reset + LIMIT_MARGIN_SECONDS)
                    retry_after = retry_after_seconds(response, wall)
                    if retry_after is None and response.status_code >= 400 and reset is not None:
                        retry_after = reset + LIMIT_MARGIN_SECONDS
                    if retry_after is not None:
                        # Kept whatever the answer was, whether or not it is tried again.
                        hold_until(now + retry_after)
                    status = response.status_code
                    asked = (
                        f" and asked this project to wait {retry_after:g} s"
                        if retry_after is not None
                        else ""
                    )
                    key_only = self._only_this_key(host, status, retry_after, remaining, reset)
                    if key_only:
                        self._slow_key(timer, f"{shown} answered HTTP 429 and named no wait")
                    elif status == REFUSAL_STATUS or status in RETRY_STATUSES or asked:
                        # A refusal, a limit reached or a wait asked for, even on an
                        # answer that is not retried, ends the allowance for every key
                        # on the host.
                        self._end_allowance(host, f"{shown} answered HTTP {status}{asked}")
                    elif remaining == 0 and reset is not None:
                        self._end_allowance(
                            host, f"{shown} said no requests are left for {reset:g} s"
                        )
                    if (
                        status == REFUSAL_STATUS
                        and timer.answered
                        and refusals < MAX_REFUSAL_RETRIES
                    ):
                        refusals += 1
                        wait = REFUSAL_COOL_DOWN_SECONDS if retry_after is None else retry_after
                        hold_until(now + wait)
                        timer.slow_down *= REFUSAL_SLOW_DOWN
                        gap = self.min_interval * timer.slow_down
                        self._note(
                            f"refused {shown} with HTTP 403 part-way through; "
                            f"waited {wait:g} s and went on with {gap:g} s between requests"
                        )
                        continue
                    if status not in RETRY_STATUSES or status in return_at_once:
                        if status < 400:
                            timer.answered = True
                        return response
                    problem = f"HTTP {status}"

                asked = (
                    f"; the server asked to wait {retry_after:g} s"
                    if retry_after is not None
                    else ""
                )
                if attempt == self.max_retries:
                    raise FeedError(
                        f"gave up on {shown} after {attempt + 1} attempts: {problem}{asked}"
                    )
                if retry_after is None:
                    # Only this key waits when the answer slowed only this key.
                    backoff = now + self.backoff_seconds * 2**attempt
                    if key_only:
                        timer.hold_until(backoff)
                    else:
                        hold_until(backoff)
                attempt += 1
                self._note(f"{problem} from {shown}{asked}; tried again")

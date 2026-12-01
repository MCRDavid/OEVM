"""Fetch every page of an OCPI 2.2.1 list endpoint (locations or tariffs).

Paging follows OCPI 2.2.1 section 4.1.4.1 ("GET", under "Pagination"): follow the
Link header with rel="next"; if a server sends X-Total-Count but no Link, step on with
offset instead. date_from and limit are sent on the first request; servers keep them in
their Link.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlencode, urljoin, urlsplit

import httpx

from adapters.http import FeedError, PoliteClient, redact_url, server_hint, with_params
from adapters.progress import NO_PROGRESS, PageProgress

KEPT_HEADERS = (
    "content-type",
    "link",
    "x-total-count",
    "x-limit",
    "retry-after",
    "access-control-allow-origin",
    "ratelimit",
    "ratelimit-limit",
    "ratelimit-remaining",
    "ratelimit-reset",
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
    "x-ratelimit-reset",
)
PAGE_SAFETY_LIMIT = 10_000


@dataclass
class Page:
    """One response, kept so it can be saved as a fixture. Contains no credentials."""

    url: str
    status_code: int
    headers: dict[str, str]
    body: object

    def to_exchange(self) -> dict:
        return {
            "request": {"method": "GET", "url": self.url},
            "response": {
                "status_code": self.status_code,
                "headers": self.headers,
                "body": self.body,
            },
        }


@dataclass
class ModuleFetch:
    module: str
    endpoint: str
    records: list[dict] = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)
    total_reported: int | None = None
    complete: bool = False


def format_ocpi_datetime(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _int_header(response: httpx.Response, name: str) -> int | None:
    value = response.headers.get(name, "").strip()
    return int(value) if re.fullmatch(r"[0-9]+", value) else None


def _same_site(url: str, other: str) -> bool:
    a, b = urlsplit(url), urlsplit(other)
    return (a.scheme, a.netloc) == (b.scheme, b.netloc)


def _ocpi_data(body: object, url: str, envelope: str = "ocpi", module: str = "") -> list:
    """Return the records in a response, checking its wrapper.

    With envelope "data_list" (an operator file setting), a body with no status_code is
    accepted if it holds a list in "data" and a null or empty "error". A status_code, when
    present, is always checked. With envelope "by_module", "data" is an object holding an
    OCPI response object for each module, and the one named `module` is checked and read.
    With envelope "module_lists" (passed by a custom adapter, such as adapters.osprey), the
    body is an object holding a list of OCPI records under each module's name, with no
    OCPI response object at all, and the list named `module` is read.
    """
    if envelope == "module_lists":
        records = body.get(module) if isinstance(body, dict) else None
        if not isinstance(records, list):
            raise FeedError(f"{redact_url(url)} returned no list of {module!r}")
        return records
    if envelope == "by_module":
        modules = body.get("data") if isinstance(body, dict) else None
        if not isinstance(modules, dict) or module not in modules:
            raise FeedError(f"{redact_url(url)} returned no {module!r} object in 'data'")
        body, envelope = modules[module], "ocpi"
    if not isinstance(body, dict):
        raise FeedError(f"{redact_url(url)} did not return an OCPI response object")
    if "status_code" not in body:
        if envelope != "data_list":
            raise FeedError(f"{redact_url(url)} did not return an OCPI response object")
        if body.get("error"):
            raise FeedError(f"{redact_url(url)} returned an error: {body.get('message')}")
    elif not 1000 <= int(body["status_code"]) <= 1999:
        raise FeedError(
            f"{redact_url(url)} returned OCPI status {body['status_code']}: "
            f"{body.get('status_message')}"
        )
    data = body.get("data")
    if not isinstance(data, list):
        raise FeedError(f"{redact_url(url)} returned no list of records in 'data'")
    return data


def fetch_module(
    client: PoliteClient,
    module: str,
    endpoint: str,
    *,
    date_from: datetime | None = None,
    page_size: int | None = None,
    max_pages: int | None = None,
    progress: PageProgress = NO_PROGRESS,
    envelope: str = "ocpi",
    responses: dict[str, httpx.Response] | None = None,
    stop_at_total: bool = False,
) -> ModuleFetch:
    """Fetch all pages of one module, or the first `max_pages` pages.

    envelope is the operator file's response_envelope setting (see _ocpi_data). responses,
    if given, keeps each response by URL and is reused for a URL already fetched, so a
    feed that answers every module from one URL is requested once. With stop_at_total,
    paging stops once X-Total-Count records have arrived, even if the server still sends a
    next link (Eco-Movement's PCPR API links to an empty page past the end).

    Saved pages and error messages have the operator's key removed, in case a server
    echoes it back in a header, a link or the body. If a page fails, the FeedError carries
    what was fetched before it as `partial`, marked incomplete, so the run log can say how
    far the fetch got.
    """
    result = ModuleFetch(module=module, endpoint=endpoint)
    try:
        return _fetch_pages(
            client,
            result,
            date_from=date_from,
            page_size=page_size,
            max_pages=max_pages,
            progress=progress,
            envelope=envelope,
            responses=responses,
            stop_at_total=stop_at_total,
        )
    except FeedError as exc:
        error = FeedError(client.redact(str(exc)))
        error.partial = result
        raise error from None


def _fetch_pages(
    client: PoliteClient,
    result: ModuleFetch,
    *,
    date_from: datetime | None,
    page_size: int | None,
    max_pages: int | None,
    progress: PageProgress,
    envelope: str,
    responses: dict[str, httpx.Response] | None,
    stop_at_total: bool,
) -> ModuleFetch:
    module, endpoint = result.module, result.endpoint
    params = {}
    if date_from is not None:
        params["date_from"] = format_ocpi_datetime(date_from)
    if page_size is not None:
        params["limit"] = str(page_size)
    url: str | None = f"{endpoint}?{urlencode(params, safe=':')}" if params else endpoint

    seen_urls: set[str] = set()
    received = 0
    while url is not None:
        if max_pages is not None and len(result.pages) >= max_pages:
            progress.module_done(
                module, pages=len(result.pages), records=len(result.records), complete=False
            )
            return result
        if url in seen_urls or len(result.pages) >= PAGE_SAFETY_LIMIT:
            raise FeedError(f"paging did not finish at {redact_url(url)}")
        seen_urls.add(url)

        response = responses.get(url) if responses is not None else None
        if response is None:
            response = client.get(url)
            if responses is not None:
                responses[url] = response
        if response.status_code != 200:
            raise FeedError(
                f"{client.describe(url)} returned HTTP {response.status_code}"
                f"{server_hint(response)}"
            )
        try:
            body = client.redact(response.json())
        except ValueError as exc:
            raise FeedError(f"{redact_url(url)} did not return JSON") from exc
        data = _ocpi_data(body, url, envelope, module)

        result.records.extend(data)
        result.pages.append(
            Page(
                url=client.redact(redact_url(url)),
                status_code=response.status_code,
                headers=client.redact(
                    {k: response.headers[k] for k in KEPT_HEADERS if k in response.headers}
                ),
                body=body,
            )
        )
        result.total_reported = _int_header(response, "X-Total-Count")
        received += len(data)
        progress.page(
            module,
            pages=len(result.pages),
            records=len(result.records),
            total_records=result.total_reported,
        )

        next_link = response.links.get("next", {}).get("url")
        if (
            stop_at_total
            and result.total_reported is not None
            and received >= result.total_reported
        ):
            url = None
        elif next_link:
            url = urljoin(url, next_link)
            if not _same_site(url, endpoint):
                raise FeedError(f"next page link leaves {endpoint}: {redact_url(url)}")
        elif data and result.total_reported is not None and received < result.total_reported:
            url = with_params(url, {"offset": str(received)})
        else:
            url = None

    result.complete = True
    progress.module_done(
        module, pages=len(result.pages), records=len(result.records), complete=True
    )
    return result

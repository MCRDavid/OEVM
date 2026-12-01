"""Adapter for Connected Kerb's CPMS Public API (registry: id connected_kerb, adapter custom).

Connected Kerb's API, documented at https://api.cpms.connectedkerb.co.uk/api-docs (read
2026-12-01), sends records close to OCPI 2.2.1 but not the same. The differences, recorded
as findings in operators/connected_kerb.yaml, are:

- Sites come from GET .../charging-pools and tariffs from GET .../tariffs, each as
  {"pagination": {...}, "data": [...]}, with no OCPI response wrapper, paged by page and
  limit (at most 1000) rather than by Link headers. A pool is an OCPI 2.2.1 Location.
- Connectors name their tariffs in tariif_ids rather than tariff_ids. The meaning is the
  same, so it is read as tariff_ids.
- Price components give stepSize rather than step_size, read the same way.

Each record is given its OCPI 2.2.1 names, then converted by
adapters.ocpi_221.convert_records, so the publish rule and every model rule apply.
Anything else is passed on unchanged, for the converter to skip or record as unknown.
"""

from datetime import UTC, datetime

from adapters.http import FeedError, PoliteClient, redact_url, server_hint, with_params
from adapters.ocpi_221 import MODULES, AdapterResult, convert_records
from adapters.ocpi_221.client import KEPT_HEADERS, ModuleFetch, Page
from adapters.ocpi_221.normalise import IssueLog
from adapters.progress import NO_PROGRESS, PageProgress
from schema.operator import OperatorConfig

PAGE_SIZE = 1000  # the most the documentation allows
PAGE_SAFETY_LIMIT = 1000
RENAMED_CONNECTOR = (("tariif_ids", "tariff_ids"),)
RENAMED_COMPONENT = (("stepSize", "step_size"),)


def _whole(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or value != int(value):
        return None
    return int(value)


def _read_page(client: PoliteClient, url: str) -> tuple[list, dict, Page]:
    response = client.get(url)
    if response.status_code != 200:
        raise FeedError(
            f"{client.describe(url)} returned HTTP {response.status_code}{server_hint(response)}"
        )
    try:
        body = client.redact(response.json())
    except ValueError as exc:
        raise FeedError(f"{redact_url(url)} did not return JSON") from exc
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list):
        raise FeedError(f"{redact_url(url)} returned no list of records in 'data'")
    pagination = body.get("pagination")
    headers = {k: response.headers[k] for k in KEPT_HEADERS if k in response.headers}
    page = Page(client.redact(redact_url(url)), 200, client.redact(headers), body)
    return data, pagination if isinstance(pagination, dict) else {}, page


def fetch_pages(
    client: PoliteClient,
    module: str,
    endpoint: str,
    *,
    page_size: int,
    max_pages: int | None,
    progress: PageProgress,
) -> ModuleFetch:
    """Every page of one endpoint, or the first max_pages. Stops after the page the
    pagination object calls the last, or at a page with fewer records than asked for. A
    fetch that ends with fewer records than its totalCount is a FeedError."""
    result = ModuleFetch(module, endpoint)
    try:
        for number in range(1, PAGE_SAFETY_LIMIT + 1):
            if max_pages is not None and number > max_pages:
                progress.module_done(
                    module, pages=len(result.pages), records=len(result.records), complete=False
                )
                return result
            url = with_params(endpoint, {"limit": str(page_size), "page": str(number)})
            data, pagination, page = _read_page(client, url)
            result.records.extend(data)
            result.pages.append(page)
            result.total_reported = _whole(pagination.get("totalCount"))
            total_pages = _whole(pagination.get("totalPages"))
            progress.page(
                module,
                pages=number,
                records=len(result.records),
                total_records=result.total_reported,
                total_pages=total_pages,
            )
            if (total_pages is not None and number >= total_pages) or len(data) < page_size:
                break
        else:
            raise FeedError(f"paging did not finish at {redact_url(endpoint)}")
        total = result.total_reported
        if total is not None and len(result.records) < total:
            raise FeedError(
                f"{redact_url(endpoint)} reported {total} records but sent {len(result.records)}"
            )
    except FeedError as exc:
        error = FeedError(client.redact(str(exc)))
        error.partial = result
        raise error from None
    result.complete = True
    progress.module_done(
        module, pages=len(result.pages), records=len(result.records), complete=True
    )
    return result


def _renamed(raw: object, names: tuple[tuple[str, str], ...]) -> object:
    if not isinstance(raw, dict):
        return raw
    record = dict(raw)
    for old, new in names:
        if new not in raw and old in raw:
            record[new] = record.pop(old)
    return record


def ocpi_location(raw: object) -> object:
    """Reshape one charging pool into an OCPI 2.2.1 Location."""
    if not isinstance(raw, dict) or not isinstance(raw.get("evses"), list):
        return raw
    evses = []
    for evse in raw["evses"]:
        if isinstance(evse, dict) and isinstance(evse.get("connectors"), list):
            connectors = [_renamed(c, RENAMED_CONNECTOR) for c in evse["connectors"]]
            evse = {**evse, "connectors": connectors}
        evses.append(evse)
    return {**raw, "evses": evses}


def ocpi_tariff(raw: object) -> object:
    """Reshape one tariff into an OCPI 2.2.1 Tariff."""
    if not isinstance(raw, dict) or not isinstance(raw.get("elements"), list):
        return raw
    elements = []
    for element in raw["elements"]:
        if isinstance(element, dict) and isinstance(element.get("price_components"), list):
            components = [_renamed(c, RENAMED_COMPONENT) for c in element["price_components"]]
            element = {**element, "price_components": components}
        elements.append(element)
    return {**raw, "elements": elements}


def fetch(
    config: OperatorConfig,
    client: PoliteClient,
    *,
    date_from: datetime | None = None,
    page_size: int | None = None,
    max_pages: int | None = None,
    now: datetime | None = None,
    progress: PageProgress = NO_PROGRESS,
    statuses_only: bool = False,
) -> AdapterResult:
    """Fetch every charging pool, then every tariff, and convert them. With statuses_only,
    for a status refresh, the charging pools alone."""
    if date_from is not None:
        raise FeedError(f"{config.id}: this adapter reads the whole feed; no date_from")
    size = PAGE_SIZE if page_size is None else max(1, min(PAGE_SIZE, page_size))
    fetched_at = now or datetime.now(UTC).replace(microsecond=0)
    modules: dict[str, ModuleFetch] = {}
    for module in ("locations",) if statuses_only else MODULES:
        try:
            modules[module] = fetch_pages(
                client,
                module,
                config.endpoints[module].url,
                page_size=size,
                max_pages=max_pages,
                progress=progress,
            )
        except FeedError as exc:
            # Say how far the fetch got, for the run log (pipeline.run.failure_log).
            if exc.partial:
                modules[module] = exc.partial
            exc.modules = modules
            raise
    result = AdapterResult(config.id, fetched_at, modules, statuses_only=statuses_only)
    issues = IssueLog()
    convert_records(
        config,
        result,
        locations=[ocpi_location(raw) for raw in modules["locations"].records],
        tariffs=[] if statuses_only else [ocpi_tariff(t) for t in modules["tariffs"].records],
        issues=issues,
    )
    result.issues = [client.redact(line) for line in issues.lines()]
    return result

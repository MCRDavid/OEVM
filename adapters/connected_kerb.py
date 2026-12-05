"""Adapter for Connected Kerb's CPMS Public API (registry: id connected_kerb, adapter custom).

Connected Kerb's API, documented at https://api.cpms.connectedkerb.co.uk/api-docs (read
2026-12-01), sends records close to OCPI 2.2.1 but not the same. The differences, recorded
as findings in operators/connected_kerb.yaml, are:

- Sites come from GET .../charging-pools and tariffs from GET .../tariffs, each as
  {"pagination": {...}, "data": [...]}, with no OCPI response wrapper, paged by page and
  limit (at most 1000) rather than by Link headers. A pool has the fields of an OCPI 2.2.1
  Location and is read as one.
- Price components give stepSize rather than step_size. The meaning is the same, so it is
  read as step_size.
- The pages have no sort order to ask for, and the order can change while they are read, so
  a record can come twice and push another out (finding of 2026-12-03). When fewer
  different records arrive than totalCount, every page is read again, up to MAX_READS
  reads in all, keeping the last copy of each id.

Pools are converted as sent and tariffs with step_size, by adapters.ocpi_221.convert_records,
so the publish rule and every model rule apply. Anything else is passed on unchanged, for
the converter to skip or record as unknown.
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
# Whole reads of an endpoint whose records moved between pages. The daily fetch needed
# three on 2026-12-04 and four on 2026-12-05 before every pool had come once, so there is
# room for more. Eight reads are 24 requests at the 4 s gap, inside 20 a minute.
MAX_READS = 8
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


def _record_id(record: object) -> str | None:
    value = record.get("id") if isinstance(record, dict) else None
    return value if isinstance(value, str) and value else None


def _distinct(records: list) -> list:
    """One copy of each id, the last one read, where it was first read; records with no
    id are all kept, after the others."""
    by_id: dict[str, object] = {}
    unnamed = []
    for record in records:
        key = _record_id(record)
        if key is None:
            unnamed.append(record)
        else:
            by_id[key] = record
    return [*by_id.values(), *unnamed]


def fetch_pages(
    client: PoliteClient,
    module: str,
    endpoint: str,
    *,
    page_size: int,
    max_pages: int | None,
    progress: PageProgress,
    issues: IssueLog | None = None,
) -> ModuleFetch:
    """Every page of one endpoint, or the first max_pages. A read stops after the page the
    pagination object calls the last, or at a page with fewer records than asked for. When
    the read gives fewer different records than its totalCount, because records moved
    between pages while they were read, every page is read again (up to MAX_READS reads),
    keeping the last copy of each id. A fetch that still has fewer different records than
    its totalCount is a FeedError."""
    result = ModuleFetch(module, endpoint)
    kept: list = []
    try:
        for read in range(1, MAX_READS + 1):
            records: list = []
            for number in range(1, PAGE_SAFETY_LIMIT + 1):
                if max_pages is not None and number > max_pages:
                    progress.module_done(
                        module, pages=len(result.pages), records=len(result.records), complete=False
                    )
                    return result
                url = with_params(endpoint, {"limit": str(page_size), "page": str(number)})
                data, pagination, page = _read_page(client, url)
                records.extend(data)
                result.records = [*kept, *records]
                result.pages.append(page)
                result.total_reported = _whole(pagination.get("totalCount"))
                total_pages = _whole(pagination.get("totalPages"))
                progress.page(
                    module,
                    pages=number,
                    records=len(records),
                    total_records=result.total_reported,
                    total_pages=total_pages,
                )
                if (total_pages is not None and number >= total_pages) or len(data) < page_size:
                    break
            else:
                raise FeedError(f"paging did not finish at {redact_url(endpoint)}")
            kept = records if read == 1 else _distinct([*kept, *records])
            result.records = kept
            total = result.total_reported
            different = len(_distinct(kept))
            if total is None or different >= total:
                break
            if read < MAX_READS and issues is not None:
                issues.add(
                    f"{module}: {different} different records of the {total} reported, as "
                    "records moved between pages while they were read; every page read again"
                )
        else:
            raise FeedError(
                f"{redact_url(endpoint)} reported {total} records but sent {different} "
                f"different ones in {MAX_READS} reads"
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
    issues = IssueLog()
    for module in ("locations",) if statuses_only else MODULES:
        try:
            modules[module] = fetch_pages(
                client,
                module,
                config.endpoints[module].url,
                page_size=size,
                max_pages=max_pages,
                progress=progress,
                issues=issues,
            )
        except FeedError as exc:
            # Say how far the fetch got, for the run log (pipeline.run.failure_log).
            if exc.partial:
                modules[module] = exc.partial
            exc.modules = modules
            raise
    result = AdapterResult(config.id, fetched_at, modules, statuses_only=statuses_only)
    convert_records(
        config,
        result,
        locations=modules["locations"].records,
        tariffs=[] if statuses_only else [ocpi_tariff(t) for t in modules["tariffs"].records],
        issues=issues,
    )
    result.issues = [client.redact(line) for line in issues.lines()]
    return result

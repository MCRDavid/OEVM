"""Adapter for standard OCPI 2.2.1 feeds (registry adapter name: ocpi_221).

Fetches the locations and tariffs modules and converts them to the project's models.
Records that cannot be used are skipped and logged, as OCPI 2.2.1 section 4.1.4.1
advises, so one bad record never hides the rest of a feed.

Locations with publish set to false are never kept: OCPI 2.2.1 says such a location may
not be published on a website or app. Locations without a publish flag are skipped too,
unless the operator file records the owner's decision to show them (see
normalise.publish_allowed). Locations the owner decided to leave off, such as test sites,
are skipped by their exact OCPI id (normalise.excluded_by_owner). Other adapters reuse
`convert_records`, so the same rules apply to every feed.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import ValidationError

from adapters.http import FeedError, PoliteClient
from adapters.ocpi_221.client import ModuleFetch, fetch_module
from adapters.ocpi_221.normalise import (
    IssueLog,
    excluded_by_owner,
    location_from_ocpi,
    location_record_id,
    publish_allowed,
    tariff_from_ocpi,
)
from adapters.progress import NO_PROGRESS, PageProgress
from schema.models import SHARED_ID_MARK, Location, Tariff
from schema.operator import OperatorConfig

MODULES = ("locations", "tariffs")


@dataclass
class AdapterResult:
    operator_id: str
    fetched_at: datetime
    modules: dict[str, ModuleFetch]
    locations: list[Location] = field(default_factory=list)
    tariffs: list[Tariff] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    requests: int = 0
    # Ids of location records the feed sent but this result leaves out: not to be
    # published, or unreadable. A snapshot built from a fetch of changes removes them.
    dropped_location_ids: list[str] = field(default_factory=list)
    # True for a status refresh (adapters.statuses): the locations module alone, with no
    # tariffs, so the result gives statuses only and is never published as map files.
    statuses_only: bool = False

    @property
    def complete(self) -> bool:
        return all(module.complete for module in self.modules.values())


def endpoint_for(config: OperatorConfig, module: str) -> str:
    if module in config.endpoints:
        return config.endpoints[module].url
    if config.base_url != "unknown":
        return f"{config.base_url.rstrip('/')}/{module}"
    raise FeedError(f"{config.id}: no {module} endpoint or base_url is known")


def endpoints_for(config: OperatorConfig, module: str) -> list[str]:
    """Every URL to read for one module: the operator's own, then each in more_endpoints."""
    more = [getattr(pair, module).url for pair in config.more_endpoints]
    return [endpoint_for(config, module), *more]


def _combined(module: str, fetches: list[ModuleFetch]) -> ModuleFetch:
    """One module's fetches from several files, as if from one feed."""
    if len(fetches) == 1:
        return fetches[0]
    totals = [fetch.total_reported for fetch in fetches]
    return ModuleFetch(
        module=module,
        endpoint=fetches[0].endpoint,
        records=[record for fetch in fetches for record in fetch.records],
        pages=[page for fetch in fetches for page in fetch.pages],
        total_reported=None if None in totals else sum(totals),
        complete=all(fetch.complete for fetch in fetches),
    )


def _sources(fetches: list[ModuleFetch]) -> dict[str, str]:
    """Each record id with the URL of the file it came from; a later file wins."""
    return {str(raw.get("id")): fetch.endpoint for fetch in fetches for raw in fetch.records}


def _describe(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        error = exc.errors()[0]
        location = ".".join(str(part) for part in error["loc"])
        return f"{location}: {error['msg']}" if location else error["msg"]
    if isinstance(exc, KeyError):
        return f"missing field {exc}"
    return str(exc) or type(exc).__name__


def _latest_by_id(records: list[dict], kind: str, issues: IssueLog) -> list[dict]:
    """Keep one copy of each record with an id; a later copy replaces an earlier one."""
    latest: dict[tuple, dict] = {}
    for raw in records:
        key = (raw.get("country_code"), raw.get("party_id"), raw.get("id"))
        if key in latest:
            issues.add(f"duplicate {kind} record; kept the last copy")
        latest[key] = raw
    return list(latest.values())


def _evse_uids(raw: dict) -> set[str]:
    evses = raw.get("evses")
    return {
        str(evse["uid"])
        for evse in (evses if isinstance(evses, list) else [])
        if isinstance(evse, dict) and evse.get("uid") not in (None, "")
    }


def _same_place(raw: dict, other: dict) -> bool:
    """False only when two records are clearly two places: both list EVSEs, none is in
    both, and their coordinates differ."""
    uids, others = _evse_uids(raw), _evse_uids(other)
    if not uids or not others or uids & others:
        return True
    return raw.get("coordinates") == other.get("coordinates")


def _locations_to_keep(records: list[dict], issues: IssueLog) -> list[tuple[dict, str]]:
    """Each location record once, with what to add to its id: nothing, but for a shared id.

    A later copy replaces an earlier one. Two places that a feed gives the same id are
    both kept (Shell Recharge's feed, 24 December 2026, for 49 ids). The one whose EVSE
    uid sorts first keeps the id as published, and the others get their own first EVSE
    uid added, so an id never depends on the order the feed sends the records in.
    """
    places: dict[tuple, list[dict]] = {}
    for raw in records:
        key = (raw.get("country_code"), raw.get("party_id"), raw.get("id"))
        found = places.setdefault(key, [])
        copy_of = next((n for n, other in enumerate(found) if _same_place(raw, other)), None)
        if copy_of is None:
            if found:
                issues.add("location id also used for another place; both kept")
            found.append(raw)
        else:
            issues.add("duplicate location record; kept the last copy")
            found[copy_of] = raw
    kept = []
    for found in places.values():
        first, *rest = sorted(found, key=lambda raw: min(_evse_uids(raw), default=""))
        kept.append((first, ""))
        kept += [(raw, f"{SHARED_ID_MARK}{min(_evse_uids(raw))}") for raw in rest]
    return kept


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
    if config.adapter != "ocpi_221":
        raise FeedError(f"{config.id} uses the {config.adapter} adapter, not ocpi_221")
    return fetch_feed(
        config,
        client,
        date_from=date_from,
        page_size=page_size,
        max_pages=max_pages,
        now=now,
        progress=progress,
        statuses_only=statuses_only,
    )


def fetch_feed(
    config: OperatorConfig,
    client: PoliteClient,
    *,
    date_from: datetime | None = None,
    page_size: int | None = None,
    max_pages: int | None = None,
    now: datetime | None = None,
    progress: PageProgress = NO_PROGRESS,
    stop_at_total: bool = False,
    statuses_only: bool = False,
) -> AdapterResult:
    """Fetch and convert an OCPI 2.2.1 feed, whatever the operator file's adapter name.

    For adapters that are a thin layer over this one, such as eco_movement_pcpr.
    stop_at_total is passed to fetch_module. With statuses_only, for a status refresh,
    only the locations module is fetched and no tariff is read.
    """
    fetched_at = now or datetime.now(UTC).replace(microsecond=0)
    wanted = ("locations",) if statuses_only else MODULES
    fetched: dict[str, list[ModuleFetch]] = {module: [] for module in wanted}
    # One URL answers every module (response_envelope by_module): request it once.
    responses = {} if config.response_envelope == "by_module" else None
    for module in wanted:
        try:
            for endpoint in endpoints_for(config, module):
                fetched[module].append(
                    fetch_module(
                        client,
                        module,
                        endpoint,
                        date_from=date_from,
                        page_size=page_size,
                        max_pages=max_pages,
                        progress=progress,
                        envelope=config.response_envelope,
                        responses=responses,
                        stop_at_total=stop_at_total,
                    )
                )
        except FeedError as exc:
            # Say how far the fetch got, for the run log (pipeline.run.failure_log).
            if exc.partial:
                fetched[module].append(exc.partial)
            exc.modules = {
                name: _combined(name, fetches) for name, fetches in fetched.items() if fetches
            }
            raise
    modules = {module: _combined(module, fetches) for module, fetches in fetched.items()}
    result = AdapterResult(
        operator_id=config.id, fetched_at=fetched_at, modules=modules, statuses_only=statuses_only
    )
    issues = IssueLog()
    several = bool(config.more_endpoints)
    convert_records(
        config,
        result,
        locations=modules["locations"].records,
        tariffs=[] if statuses_only else modules["tariffs"].records,
        issues=issues,
        location_sources=_sources(fetched["locations"]) if several else None,
        tariff_sources=_sources(fetched["tariffs"]) if several and not statuses_only else None,
    )
    result.issues = [client.redact(line) for line in issues.lines()]
    return result


def _dropped(result: AdapterResult, raw: dict, config: OperatorConfig, added: str) -> None:
    record_id = location_record_id(raw, config)
    if record_id is not None:
        result.dropped_location_ids.append(record_id + added)


def convert_records(
    config: OperatorConfig,
    result: AdapterResult,
    *,
    locations: list[dict],
    tariffs: list[dict],
    issues: IssueLog,
    location_sources: dict[str, str] | None = None,
    tariff_sources: dict[str, str] | None = None,
) -> None:
    """Convert OCPI 2.2.1 location and tariff objects into result, logging any problems.

    location_sources and tariff_sources map a record id to the URL it was fetched from,
    for feeds that serve records from several URLs (one tariff per request, or one file
    per site); otherwise each record's source is its module's endpoint.
    """
    endpoint = result.modules["locations"].endpoint
    for raw, added in _locations_to_keep(locations, issues):
        if not publish_allowed(raw, config, issues) or excluded_by_owner(raw, config, issues):
            _dropped(result, raw, config, added)
            continue
        source = (location_sources or {}).get(str(raw.get("id")), endpoint)
        try:
            location = location_from_ocpi(
                raw, config, source_url=source, fetched_at=result.fetched_at, issues=issues
            )
            result.locations.append(
                location.model_copy(update={"id": location.id + added}) if added else location
            )
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            issues.add(f"location {raw.get('id')!r} skipped: {_describe(exc)}")
            _dropped(result, raw, config, added)

    if "tariffs" not in result.modules:
        return  # a status refresh reads no tariffs
    endpoint = result.modules["tariffs"].endpoint
    for raw in _latest_by_id(tariffs, "tariff", issues):
        source = (tariff_sources or {}).get(str(raw.get("id")), endpoint)
        try:
            result.tariffs.append(
                tariff_from_ocpi(
                    raw, config, source_url=source, fetched_at=result.fetched_at, issues=issues
                )
            )
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            issues.add(f"tariff {raw.get('id')!r} skipped: {_describe(exc)}")

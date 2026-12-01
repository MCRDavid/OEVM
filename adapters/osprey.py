"""Adapter for Osprey Charging's open data API (registry: id osprey, adapter custom).

Osprey serves its open data under the Public Charge Point Regulations 2023 from one
address, behind HTTP Basic sign-in (auth method basic), with every location and tariff in
one response. The differences from OCPI 2.2.1, recorded as findings in
operators/osprey.yaml on 2026-12-01, are:

- The response is not an OCPI response object: it is an object holding the list of
  locations under "locations" and the list of tariffs under "tariffs", with no
  status_code or data. Both are read from one request (the module_lists envelope of
  adapters.ocpi_221.client).
- Tariffs give their field names in camelCase (priceComponents, stepSize, lastUpdated)
  where OCPI 2.2.1 uses snake_case (price_components, step_size, last_updated), and give
  no country_code or party_id. Each name is read as its OCPI 2.2.1 equivalent where the
  snake_case name is not also given, and the operator file's country and party codes are
  used. Values are never changed.

Locations already use OCPI 2.2.1 names. Every record is then converted by
adapters.ocpi_221.convert_records, so the publish rule and every model rule apply, and
anything without the expected shape is passed on unchanged for the converter to skip or
record as unknown.
"""

import re
from datetime import UTC, datetime

from adapters.http import FeedError, PoliteClient
from adapters.ocpi_221 import MODULES, AdapterResult, convert_records
from adapters.ocpi_221.client import ModuleFetch, fetch_module
from adapters.ocpi_221.normalise import IssueLog
from adapters.progress import NO_PROGRESS, PageProgress
from schema.operator import OperatorConfig

ENVELOPE = "module_lists"
_CAPITAL = re.compile(r"(?<=[a-z0-9])([A-Z])")


def snake_case(name: str) -> str:
    """A camelCase field name in OCPI's snake_case, for example stepSize to step_size."""
    return _CAPITAL.sub(r"_\1", name).lower()


def snake_case_keys(value: object) -> object:
    """value with every object's camelCase field names given their snake_case form.

    A name is renamed only if the object does not also give the snake_case name, so
    nothing the feed sends is overwritten. Values are kept exactly as sent.
    """
    if isinstance(value, list):
        return [snake_case_keys(item) for item in value]
    if not isinstance(value, dict):
        return value
    renamed = {}
    for key, item in value.items():
        new = snake_case(key) if isinstance(key, str) else key
        if new != key and new in value:
            new = key
        renamed[new] = snake_case_keys(item)
    return renamed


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
    """Fetch Osprey's one response and convert its locations and tariffs. With
    statuses_only, for a status refresh, the locations alone, from the same one request."""
    if date_from is not None or page_size is not None:
        raise FeedError(f"{config.id}: Osprey's API documents no date_from or page size")
    fetched_at = now or datetime.now(UTC).replace(microsecond=0)
    # One URL answers every module: keep its response so it is requested once.
    responses: dict = {}
    modules: dict[str, ModuleFetch] = {}
    for module in ("locations",) if statuses_only else MODULES:
        try:
            modules[module] = fetch_module(
                client,
                module,
                config.endpoints[module].url,
                max_pages=max_pages,
                progress=progress,
                envelope=ENVELOPE,
                responses=responses,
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
        locations=modules["locations"].records,
        tariffs=[] if statuses_only else [snake_case_keys(t) for t in modules["tariffs"].records],
        issues=issues,
    )
    result.issues = [client.redact(line) for line in issues.lines()]
    return result

"""Adapter for Qwello's public data (registry: id qwello, adapter custom).

Qwello sent a guide to its public data by email on 2026-12-01
(evidence/qwello/2026-12-01-reply-email.md). The data is in Qwello's own JSON format,
not OCPI 2.2.1. The differences, recorded as findings in operators/qwello.yaml, are:

- The full dataset is {"timestamp", "groupsFull": [...], "groupsStatus": [...]}, with no
  OCPI response wrapper and no paging. Each group is a site with an address and
  coordinates; it holds charge posts ("locations"), which hold EVSEs.
- Values carry prefixes: EVSE_STATUS_ENUM_AVAILABLE, CONNECTOR_TYPE_ENUM_TYPE2,
  CONNECTOR_FORMAT_ENUM_SOCKET, POWER_TYPE_ENUM_AC. Only a prefix with one clear OCPI
  2.2.1 meaning is read: a status whose remainder is an OCPI 2.2.1 status, Type 2, socket,
  cable and DC. Anything else is passed on as sent, for the converter to record as unknown
  or read under the owner's decisions (nonstandard_statuses, assumed_ac_phases: AC gives
  no number of phases).
- There is no publish flag, country code, party id or last_updated on a site. A site's
  last update is its latest EVSE's updateAt. Most sites have no name; a site takes the
  locationName in its address, or else the one name Qwello's tariff file gives its EVSEs
  (for example "Redfern Close 37"), as published.
- Every site gives tariffId 0 and no prices. The prices are in one file of every
  station's tariff, which Qwello's public tariff page (tariff.qwello.eu, named in the
  guide) reads. Each entry names its EVSE ids, so each EVSE gets exactly the tariff that
  names it. Prices are a significand times ten to a power. A "V2" tariff's chunks become
  OCPI tariff elements: energy per kWh and a charge per minute (read as TIME per hour, per
  second like the page's script), each for its daily window. A chunk's maxCostTime above
  0 caps its charge per minute over that window, which OCPI 2.2.1 elements cannot say, so
  the tariff's text says the charge is capped and when, never the figure (prices are only
  shown through pipeline/pricing.py). The page's script shows no cap for 0. Any other
  version, or a grace period, is not read, rather than guessed.

Each site is reshaped into an OCPI 2.2.1 Location, then converted by
adapters.ocpi_221.convert_records, so the publish rule and every model rule apply.
"""

from datetime import UTC, datetime
from decimal import Decimal

from adapters.http import FeedError, PoliteClient, redact_url
from adapters.ocpi_221 import AdapterResult, convert_records
from adapters.ocpi_221.client import KEPT_HEADERS, ModuleFetch, Page
from adapters.ocpi_221.normalise import EVSE_STATUSES, IssueLog
from adapters.progress import NO_PROGRESS, PageProgress
from schema.operator import OperatorConfig, neutral_text

STATUS_PREFIX = "EVSE_STATUS_ENUM_"
STANDARDS = {"CONNECTOR_TYPE_ENUM_TYPE2": "IEC_62196_T2"}
FORMATS = {"CONNECTOR_FORMAT_ENUM_SOCKET": "SOCKET", "CONNECTOR_FORMAT_ENUM_CABLE": "CABLE"}
POWER_TYPES = {"POWER_TYPE_ENUM_DC": "DC"}
CAPABILITIES = {
    "FEATURE_ENUM_CREDIT_CARD_PAYABLE": "CREDIT_CARD_PAYABLE",
    "FEATURE_ENUM_RFID_READER": "RFID_READER",
    "FEATURE_ENUM_RESERVATION": "RESERVABLE",
}
MINUTES_A_DAY = 24 * 60


def _get(client: PoliteClient, url: str) -> tuple[object, Page]:
    """GET url and parse its JSON. Raises FeedError unless the reply is HTTP 200 JSON."""
    response = client.get(url)
    if response.status_code != 200:
        raise FeedError(f"{redact_url(url)} returned HTTP {response.status_code}")
    try:
        body = client.redact(response.json())
    except ValueError as exc:
        raise FeedError(f"{redact_url(url)} did not return JSON") from exc
    headers = {k: response.headers[k] for k in KEPT_HEADERS if k in response.headers}
    return body, Page(redact_url(url), 200, client.redact(headers), body)


def _fetch(
    client: PoliteClient, module: str, url: str, read, progress: PageProgress
) -> ModuleFetch:
    body, page = _get(client, url)
    records = read(body)
    if records is None:
        raise FeedError(f"{redact_url(url)} returned no list of {module}")
    progress.page(module, pages=1, records=len(records))
    progress.module_done(module, pages=1, records=len(records), complete=True)
    return ModuleFetch(module, url, records, [page], complete=True)


def _sites(body: object) -> list | None:
    groups = body.get("groupsFull") if isinstance(body, dict) else None
    return groups if isinstance(groups, list) else None


def _stations(body: object) -> list | None:
    return body if isinstance(body, list) else None


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _connector(raw: dict, tariff_id: str | None) -> dict:
    standard, power = raw.get("connectorStandard"), raw.get("powerType")
    return {
        "id": _text(raw.get("uuid")),
        "standard": STANDARDS.get(standard),
        "format": FORMATS.get(raw.get("connectorFormat")),
        "power_type": POWER_TYPES.get(power, power),
        "max_voltage": raw.get("voltage"),
        "max_amperage": raw.get("amperage"),
        "tariff_ids": [tariff_id] if tariff_id else [],
        "last_updated": raw.get("lastUpdated"),
    }


def _status(value: object, issues: IssueLog) -> object:
    """A status with its prefix taken off when the rest is an OCPI 2.2.1 status.

    A status whose name the run log's neutral wording rule would refuse (one of Qwello's
    says the bay is blocked in words that rule does not allow) is not an OCPI 2.2.1 value
    either, so it is read as UNKNOWN, as any such value would be, without repeating it.
    """
    if isinstance(value, str) and value.startswith(STATUS_PREFIX):
        rest = value.removeprefix(STATUS_PREFIX)
        if rest in EVSE_STATUSES:
            return rest
    if isinstance(value, str):
        try:
            neutral_text(value)
        except ValueError:
            issues.add(
                "EVSE status is not an OCPI 2.2.1 value and its name is not repeated in this "
                "log; recorded as unknown"
            )
            return "UNKNOWN"
    return value


def _evse(raw: dict, tariffs: dict[str, str], issues: IssueLog) -> dict:
    evse_id = _text(raw.get("evseId"))
    features = raw.get("features") if isinstance(raw.get("features"), list) else []
    return {
        "uid": _text(raw.get("uuid")) or evse_id,
        "evse_id": evse_id,
        "status": _status(raw.get("status"), issues),
        "capabilities": [CAPABILITIES[f] for f in features if f in CAPABILITIES],
        "connectors": [
            _connector(c, tariffs.get(evse_id or ""))
            for c in raw.get("connectors") or []
            if isinstance(c, dict)
        ],
        "last_updated": raw.get("updateAt"),
    }


def _evses(site: dict) -> list[dict]:
    return [
        evse
        for post in site.get("locations") or []
        if isinstance(post, dict)
        for evse in post.get("evses") or []
        if isinstance(evse, dict)
    ]


def _site_name(address: dict, evses: list[dict], names: dict[str, str]) -> str | None:
    """The site's own name, or else the one name Qwello's tariff file gives its EVSEs."""
    found = {names[e["evseId"]] for e in evses if e.get("evseId") in names}
    return _text(address.get("locationName")) or (found.pop() if len(found) == 1 else None)


def ocpi_location(
    raw: object, tariffs: dict[str, str], issues: IssueLog, names: dict[str, str] | None = None
) -> dict:
    """Reshape one Qwello site into an OCPI 2.2.1 Location. Raises ValueError if unusable."""
    if not isinstance(raw, dict) or not _text(raw.get("uuid")):
        raise ValueError("site has no uuid")
    address = raw.get("address") if isinstance(raw.get("address"), dict) else {}
    street = " ".join(filter(None, (_text(address.get("houseNum")), _text(address.get("street")))))
    evses = _evses(raw)
    hours = {evse.get("openingHours") for evse in evses}
    if hours and hours != {"24/7"}:
        issues.add(f"site opening hours {sorted(map(str, hours))} not read; recorded as unknown")
    updated = [e["updateAt"] for e in evses if isinstance(e.get("updateAt"), str)]
    return {
        "id": raw["uuid"].strip(),
        "name": _site_name(address, evses, names or {}),
        "address": street or None,
        "city": _text(address.get("city")),
        "postal_code": _text(address.get("zipcode")),
        "country": address.get("country"),
        "coordinates": {"latitude": raw.get("latitude"), "longitude": raw.get("longitude")},
        "opening_times": {"twentyfourseven": True} if hours == {"24/7"} else None,
        "evses": [_evse(evse, tariffs, issues) for evse in evses],
        "last_updated": max(updated) if updated else None,
    }


def _money(value: object) -> Decimal:
    """significand x 10^power as an exact decimal. Raises ValueError if not that shape."""
    if not isinstance(value, dict):
        raise ValueError(f"price {value!r} is not a significand and power")
    significand, power = value.get("significand"), value.get("power", 0)
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in (significand, power)):
        raise ValueError(f"price {value!r} is not a significand and power")
    if significand < 0:
        raise ValueError(f"price {value!r} is below zero")
    return Decimal(significand).scaleb(power)


def _clock(minutes: object) -> str:
    if not isinstance(minutes, int) or isinstance(minutes, bool):
        raise ValueError(f"time {minutes!r} is not minutes from midnight")
    if not 0 <= minutes < MINUTES_A_DAY:
        raise ValueError(f"time {minutes!r} is not minutes from midnight")
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _element(chunk: dict) -> tuple[dict, str | None]:
    """One OCPI tariff element from a V2 chunk, and its window if its time charge is capped."""
    time = chunk.get("time")
    restrictions, window = None, "all day"
    if time is not None:
        if not isinstance(time, dict):
            raise ValueError(f"chunk time {time!r} is not a start and end")
        start, end = _clock(time.get("start", 0)), _clock(time.get("end", 0))
        if start == end:
            raise ValueError(f"chunk time {time!r} starts and ends together")
        restrictions, window = {"start_time": start, "end_time": end}, f"from {start} to {end}"
    components = [
        {"type": "ENERGY", "price": float(_money(chunk.get("costPerKwh"))), "step_size": 1}
    ]
    capped = None
    if chunk.get("costPerMinute") is not None:
        per_minute = _money(chunk["costPerMinute"])
        components.append({"type": "TIME", "price": float(per_minute * 60), "step_size": 1})
        if chunk.get("maxCostTime") is not None and _money(chunk["maxCostTime"]) > 0:
            capped = window
    return {"price_components": components, "restrictions": restrictions}, capped


def ocpi_tariff(station: dict) -> dict:
    """Reshape one station's tariff into an OCPI 2.2.1 Tariff. Raises ValueError if unusable."""
    ids = sorted(i for i in station.get("id") or [] if _text(i))
    if not ids:
        raise ValueError("station names no EVSE")
    tariff = station.get("tariff")
    if not isinstance(tariff, dict) or tariff.get("version") != "V2":
        version = tariff.get("version") if isinstance(tariff, dict) else None
        raise ValueError(f"tariff version {version!r} is not read")
    if tariff.get("gracePeriodMinutes"):
        raise ValueError(f"grace period of {tariff['gracePeriodMinutes']!r} minutes not read")
    chunks = tariff.get("chunks")
    if not isinstance(chunks, list) or not chunks:
        raise ValueError("tariff has no chunks")
    elements, capped = [], []
    for chunk in chunks:
        element, cap = _element(chunk if isinstance(chunk, dict) else {})
        elements.append(element)
        if cap:
            capped.append(cap)
    record = {"id": ids[0], "currency": station.get("currency"), "elements": elements}
    if capped:
        text = f"Charge per minute capped {' and '.join(capped)}"
        record["tariff_alt_text"] = [{"language": "en", "text": text}]
    return record


def _tariffs_by_evse(
    stations: list, evse_ids: set[str], issues: IssueLog
) -> tuple[list[dict], dict[str, str]]:
    """The tariffs of stations naming EVSEs in the dataset, and each EVSE's tariff id."""
    records, by_evse = [], {}
    for station in stations:
        if not isinstance(station, dict):
            continue
        named = {i for i in station.get("id") or [] if isinstance(i, str)} & evse_ids
        if not named:
            continue
        try:
            record = ocpi_tariff(station)
        except ValueError as exc:
            issues.add(f"tariff for {sorted(named)[0]!r} not used: {exc}")
            continue
        records.append(record)
        for evse_id in named:
            if evse_id in by_evse:
                issues.add(f"EVSE {evse_id!r} named by more than one tariff; neither used")
                by_evse[evse_id] = ""
            else:
                by_evse[evse_id] = record["id"]
    return records, {k: v for k, v in by_evse.items() if v}


def _names_by_evse(stations: list, evse_ids: set[str]) -> dict[str, str]:
    """The name Qwello's tariff file gives each EVSE in the dataset, as published."""
    names = {}
    for station in stations:
        name = _text(station.get("location")) if isinstance(station, dict) else None
        if name:
            for evse_id in {i for i in station.get("id") or [] if isinstance(i, str)} & evse_ids:
                names[evse_id] = name
    return names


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
    """Fetch Qwello's full dataset, then the tariff file (one request each). With
    statuses_only, for a status refresh, the dataset alone: one request."""
    if date_from is not None or page_size is not None:
        raise FeedError(f"{config.id}: Qwello's guide documents no date_from or page size")
    fetched_at = now or datetime.now(UTC).replace(microsecond=0)
    issues = IssueLog()
    modules = {
        "locations": _fetch(
            client, "locations", config.endpoints["locations"].url, _sites, progress
        )
    }
    sites = modules["locations"].records
    tariffs: list[dict] = []
    by_evse: dict[str, str] = {}
    names: dict[str, str] = {}
    if not statuses_only:
        modules["tariffs"] = _fetch(
            client, "tariffs", config.endpoints["tariffs"].url, _stations, progress
        )
        evse_ids = {
            e["evseId"]
            for site in sites
            if isinstance(site, dict)
            for e in _evses(site)
            if isinstance(e.get("evseId"), str)
        }
        tariffs, by_evse = _tariffs_by_evse(modules["tariffs"].records, evse_ids, issues)
        names = _names_by_evse(modules["tariffs"].records, evse_ids)
        for evse_id in sorted(evse_ids - by_evse.keys()):
            issues.add(f"EVSE {evse_id!r} is named by no tariff; its price is unknown")
    locations = []
    for site in sites:
        try:
            locations.append(ocpi_location(site, by_evse, issues, names))
        except ValueError as exc:
            issues.add(f"site skipped: {exc}")
    result = AdapterResult(config.id, fetched_at, modules, statuses_only=statuses_only)
    convert_records(config, result, locations=locations, tariffs=tariffs, issues=issues)
    result.issues = [client.redact(line) for line in issues.lines()]
    return result

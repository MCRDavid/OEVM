"""Believ: a copy read once from its public charging map (registry: id believ, adapter custom).

Believ's open data API (https://api.believ.com/) answers one charger at a time, by the
label printed on it, at 100 calls a day, and has no way to list chargers. Believ's public
charging map, https://charge.believ.com/map, which its open data page links to for live
availability, lists every site and each charger's label. Under ADR 0040 (an operator's own
API with no terms of its own may be used) and the owner's decision of 21 December 2026
(ADR 0041), the map is read once, as a whole, and kept in the repository as read; the
open data API then keeps it up to date, charger by charger (a later stage).

Reading the map (read_map, run by pipeline.believ_map from a workflow started by hand):

- GET /map, then the page's own scripts, to find the ids of the two server actions the map
  calls, by their names: getLocations and getConnectorTariff. The ids change whenever
  Believ rebuilds the page, so they are found afresh on every read, never kept.
- The sites: POST /map with the getLocations action, 500 at a time, around a point in the
  middle of Great Britain with a radius that covers the whole UK, paged by offset.
- Each site's chargers: GET /api/locations/{site id}/charging-stations. Each charger's
  name is its label, and it lists its connectors with plug type and rated power in kW.
- Each connector's tariff: POST /map with the getConnectorTariff action.

The answers are kept exactly as read, gzipped, in read_copies/believ/ (sites, chargers
and tariffs), with the time the read finished. fetch() reads them on every run and makes
no request. They go through the same conversion as an OCPI 2.2.1 feed
(adapters.ocpi_221.convert_records), so every model rule applies. As for a sent copy
(ADR 0029): every record carries the time of the read, never the time of the run, its
provenance method is operator_website, and every charge point status is unknown, because
a status read once says nothing about now.

What the reshaping reads, and what it leaves out rather than guesses:

- A site becomes a Location: its id, name and coordinates as published. Its one-line
  address is split at the UK postcode into street, town and postcode; an address with no
  postcode keeps its first parts as the street and its last part as the town. The map
  gives no publish flag and no opening times.
- A charger becomes an EVSE, with its label as the physical reference printed on it.
- A connector's plug type is read as an OCPI 2.2.1 standard only for "Type 2", "CCS" and
  "CHADEMO". CCS and CHAdeMO are DC, with a tethered cable (neither exists as a socket).
  Type 2 is AC, with no number of phases and no format given, so both stay unknown unless
  the owner decides otherwise. Rated power is given in kW.
- A tariff's segments become energy prices per kWh, each for its daily window. The map
  states no VAT rate. Its overstay fee, charged only from a set time after charging ends,
  cannot be said in OCPI 2.2.1 elements, so the tariff's text says when it applies and
  never the figure (prices are only shown through pipeline/pricing.py). A session fee or a
  minimum or maximum cost is not read, and the run log says so.
"""

import gzip
import hashlib
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from adapters.http import FeedError, PoliteClient
from adapters.ocpi_221 import AdapterResult, convert_records
from adapters.ocpi_221.client import ModuleFetch, format_ocpi_datetime
from adapters.ocpi_221.normalise import IssueLog
from adapters.progress import NO_PROGRESS, PageProgress
from schema.models import Location, Tariff
from schema.operator import OperatorConfig

ROOT = Path(__file__).resolve().parent.parent
MAP_HOST = "charge.believ.com"
MAP_URL = f"https://{MAP_HOST}/map"
STATIONS_URL = f"https://{MAP_HOST}/api/locations/{{site}}/charging-stations"
LOCATIONS_ACTION = "getLocations"
TARIFF_ACTION = "getConnectorTariff"
# The map's own list asks for the sites around a point within a radius in metres. This
# point and radius take in the whole UK, Shetland and the Channel coast included.
CENTRE = (54.0, -2.5)
RADIUS_METRES = 1_000_000
SITES_PER_PAGE = 500
# The site answer pages its chargers 20 at a time; a site with more is read page by page.
STATIONS_PER_PAGE = 20
# Files of a copy, under read_copies/<operator id>/.
COPY_FILES = ("sites", "stations", "tariffs")

STANDARDS = {"Type 2": "IEC_62196_T2", "CCS": "IEC_62196_T2_COMBO", "CHADEMO": "CHADEMO"}
DC_PLUGS = {"CCS", "CHADEMO"}
POSTCODE = re.compile(r"\b([A-Z]{1,2}[0-9][A-Z0-9]? ?[0-9][A-Z]{2})\b")
ACTION = re.compile(r'createServerReference\)\("([0-9a-f]{20,})",[\w.$]+,void 0,[\w.$]+,"(\w+)"\)')
CHUNK = re.compile(r'/_next/static/chunks/[^"\'\s]+?\.js')


# Reading the map


def _json(response, what: str) -> object:
    if response.status_code != 200:
        raise FeedError(f"{what} answered HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise FeedError(f"{what} did not answer JSON") from exc


def action_result(text: str, what: str) -> object:
    """The result of a server action, from the lines of its answer ("0:...", "1:...").

    Raises FeedError unless one line holds {"success": true, "result": ...}.
    """
    for line in text.splitlines():
        head, _, body = line.partition(":")
        if not head.isalnum() or not body.startswith("{"):
            continue
        try:
            value = json.loads(body)
        except ValueError:
            continue
        if isinstance(value, dict) and "success" in value:
            if value["success"] is not True:
                raise FeedError(f"{what} did not succeed")
            return value.get("result")
    raise FeedError(f"{what} gave no result")


def action_ids(client: PoliteClient, progress: PageProgress = NO_PROGRESS) -> dict[str, str]:
    """The ids of the map's getLocations and getConnectorTariff actions, from its scripts.

    The page's own scripts are read in the order the page lists them, those of the map
    first, until both names are found. Raises FeedError if either is missing.
    """
    page = client.get(MAP_URL)
    if page.status_code != 200:
        raise FeedError(f"{MAP_URL} answered HTTP {page.status_code}")
    chunks = list(dict.fromkeys(CHUNK.findall(page.text)))
    chunks.sort(key=lambda path: "/app/map/" not in path)
    wanted, found = {LOCATIONS_ACTION, TARIFF_ACTION}, {}
    for path in chunks:
        script = client.get(f"https://{MAP_HOST}{path}")
        if script.status_code != 200:
            continue
        for action_id, name in ACTION.findall(script.text):
            if name in wanted:
                found.setdefault(name, action_id)
        if wanted <= found.keys():
            progress.page("scripts", pages=1, records=len(found))
            return found
    missing = ", ".join(sorted(wanted - found.keys()))
    raise FeedError(f"the map's scripts name no {missing} action; the map may have changed")


def _action(client: PoliteClient, action_id: str, argument: dict, what: str) -> object:
    response = client.post_json(
        MAP_URL,
        [argument],
        headers={"Next-Action": action_id, "Accept": "text/x-component"},
    )
    if response.status_code != 200:
        raise FeedError(f"{what} answered HTTP {response.status_code}")
    return action_result(response.text, what)


def read_sites(
    client: PoliteClient, action_id: str, progress: PageProgress = NO_PROGRESS
) -> list[dict]:
    """Every site on the map, paged by offset. Raises FeedError if a page is not a list,
    or if the count changes part-way."""
    sites: list[dict] = []
    count = None
    while count is None or len(sites) < count:
        argument = {
            "charging_speed_ids": [],
            "origin_lat": CENTRE[0],
            "origin_lng": CENTRE[1],
            "radius": RADIUS_METRES,
            "limit": SITES_PER_PAGE,
            "offset": len(sites),
        }
        result = _action(client, action_id, argument, "the map's site list")
        items = result.get("items") if isinstance(result, dict) else None
        total = result.get("count") if isinstance(result, dict) else None
        if not isinstance(items, list) or not isinstance(total, int):
            raise FeedError("the map's site list did not give a count and a list of sites")
        if count is not None and total != count:
            raise FeedError(f"the map's site count changed from {count} to {total} part-way")
        count = total
        if not items:
            break
        sites += items
        progress.page("sites", pages=1, records=len(sites))
    if len(sites) != count:
        raise FeedError(f"the map's site list gave {len(sites)} sites of the {count} it counted")
    return sites


def read_stations(client: PoliteClient, site_id: str, issues: IssueLog) -> list[dict]:
    """One site's chargers, 20 to a page. Raises FeedError if the answer is not a list."""
    url = STATIONS_URL.format(site=site_id)
    body = _json(client.get(url), f"the chargers of site {site_id}")
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise FeedError(f"the chargers of site {site_id} are not a list")
    stations = list(items)
    count = body.get("count") if isinstance(body.get("count"), int) else len(stations)
    while len(stations) < count:
        more = _json(
            client.get(f"{url}?offset={len(stations)}&limit={STATIONS_PER_PAGE}"),
            f"the chargers of site {site_id}",
        )
        page = more.get("items") if isinstance(more, dict) else None
        known = {s.get("id") for s in stations if isinstance(s, dict)}
        new = [s for s in page or [] if isinstance(s, dict) and s.get("id") not in known]
        if not new:
            issues.add(
                f"site {site_id} counts {count} chargers but only {len(stations)} could be read"
            )
            break
        stations += new
    return stations


def read_map(
    client: PoliteClient,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    progress: PageProgress = NO_PROGRESS,
) -> tuple[dict[str, dict], list[str]]:
    """Read the whole map once. Returns the copy's files as {name: body} and the run log.

    Every answer is kept exactly as read. The copy's time is when the read finished.
    """
    issues = IssueLog()
    actions = action_ids(client, progress)
    sites = read_sites(client, actions[LOCATIONS_ACTION], progress)
    stations: dict[str, list] = {}
    tariffs: dict[str, object] = {}
    for site in sites:
        site_id = site.get("id") if isinstance(site, dict) else None
        if not isinstance(site_id, str) or not site_id:
            issues.add("a site has no id; its chargers were not read")
            continue
        stations[site_id] = read_stations(client, site_id, issues)
        progress.page("stations", pages=1, records=len(stations))
        for station in stations[site_id]:
            for connector in station.get("connectors") or []:
                connector_id = connector.get("id") if isinstance(connector, dict) else None
                if not isinstance(connector_id, str) or connector_id in tariffs:
                    continue
                tariffs[connector_id] = _action(
                    client,
                    actions[TARIFF_ACTION],
                    {"stationId": station.get("id"), "connectorId": connector_id},
                    f"the tariff of connector {connector_id}",
                )
        progress.page("tariffs", pages=1, records=len(tariffs))
    made_at = format_ocpi_datetime(now())
    copy = {
        "sites": {"made_at": made_at, "source": MAP_URL, "count": len(sites), "items": sites},
        "stations": {"made_at": made_at, "source": STATIONS_URL, "by_site": stations},
        "tariffs": {"made_at": made_at, "source": MAP_URL, "by_connector": tariffs},
    }
    return copy, issues.lines()


def write_copy(copy: dict[str, dict], folder: Path) -> dict[str, str]:
    """Write the copy's files, gzipped, into folder. Returns each file's SHA-256."""
    folder.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for name in COPY_FILES:
        data = json.dumps(copy[name], ensure_ascii=False, sort_keys=True).encode()
        path = folder / f"{name}.json.gz"
        path.write_bytes(gzip.compress(data, mtime=0))
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def read_copy(folder: Path) -> dict[str, dict]:
    """The copy's files, as written by write_copy. Raises FeedError if one is missing or
    unreadable, or if they were not made by the same read."""
    copy = {}
    for name in COPY_FILES:
        path = folder / f"{name}.json.gz"
        try:
            copy[name] = json.loads(gzip.decompress(path.read_bytes()))
        except FileNotFoundError:
            raise FeedError(f"the copy's {name} file {path.name} is missing") from None
        except (OSError, ValueError) as exc:
            raise FeedError(f"the copy's {name} file {path.name} cannot be read: {exc}") from None
        if not isinstance(copy[name], dict):
            raise FeedError(f"the copy's {name} file {path.name} is not an object")
    if len({copy[name].get("made_at") for name in COPY_FILES}) != 1:
        raise FeedError("the copy's files were not made by the same read")
    return copy


# Reshaping into OCPI 2.2.1


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def split_address(formatted: object) -> dict[str, str | None]:
    """Street, town, postcode and country from a one-line address such as
    "Havelock Terrace, Greater London SW8 4AT, GBR"."""
    parts = (
        [p.strip() for p in (formatted or "").split(",") if p.strip()]
        if isinstance(formatted, str)
        else []
    )
    country = parts.pop() if parts and re.fullmatch(r"[A-Z]{3}", parts[-1]) else None
    postcode = town = None
    if parts:
        last = parts[-1]
        found = POSTCODE.search(last.upper())
        if found:
            postcode = found.group(1)
            town = _text(last[: found.start()] + last[found.end() :])
            parts.pop()
        elif len(parts) > 1:
            town = parts.pop()
    return {
        "address": ", ".join(parts) or None,
        "city": town,
        "postal_code": postcode,
        "country": country,
    }


def _connector(raw: dict, tariff_ids: dict[str, str]) -> dict:
    plug = raw.get("plug_type")
    power = raw.get("rated_power")
    watts = round(power * 1000) if isinstance(power, int | float) and power > 0 else None
    tariff = tariff_ids.get(raw.get("id") or "")
    return {
        "id": str(raw.get("ocpp_id")) if raw.get("ocpp_id") is not None else raw.get("id"),
        "standard": STANDARDS.get(plug, plug),
        "format": "CABLE" if plug in DC_PLUGS else None,
        "power_type": "DC" if plug in DC_PLUGS else "AC",
        "max_electric_power": watts,
        "tariff_ids": [tariff] if tariff else [],
    }


def ocpi_location(site: object, stations: list, tariff_ids: dict[str, str], made_at: str) -> dict:
    """Reshape one site and its chargers into an OCPI 2.2.1 Location. Raises ValueError
    if the site has no id."""
    if not isinstance(site, dict) or not _text(site.get("id")):
        raise ValueError("site has no id")
    evses = []
    for station in stations:
        if not isinstance(station, dict) or not _text(station.get("id")):
            continue
        evses.append(
            {
                "uid": station["id"].strip(),
                "physical_reference": _text(station.get("name")),
                "status": "UNKNOWN",
                "connectors": [
                    _connector(c, tariff_ids)
                    for c in station.get("connectors") or []
                    if isinstance(c, dict)
                ],
                "last_updated": made_at,
            }
        )
    return {
        "id": site["id"].strip(),
        "name": _text(site.get("name")),
        **split_address(site.get("formatted_address")),
        "coordinates": {"latitude": site.get("gmaps_lat"), "longitude": site.get("gmaps_lng")},
        "evses": evses,
        "last_updated": made_at,
    }


def _clock(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"([01][0-9]|2[0-4]):[0-5][0-9]", value):
        raise ValueError(f"time {value!r} is not HH:MM")
    return "00:00" if value == "24:00" else value


def ocpi_tariff(raw: object, made_at: str, issues: IssueLog) -> dict:
    """Reshape one tariff into an OCPI 2.2.1 Tariff. Raises ValueError if unusable."""
    if not isinstance(raw, dict) or not _text(raw.get("id")):
        raise ValueError("tariff has no id")
    segments = raw.get("tariff_segment_details")
    if not isinstance(segments, list) or not segments:
        raise ValueError("tariff has no price segments")
    elements = []
    for segment in sorted(
        (s for s in segments if isinstance(s, dict)), key=lambda s: str(s.get("start_time"))
    ):
        price = segment.get("kwh_price")
        if not isinstance(price, int | float) or isinstance(price, bool) or price < 0:
            raise ValueError(f"segment price {price!r} is not a price per kWh")
        start, end = _clock(segment.get("start_time")), _clock(segment.get("end_time"))
        element = {"price_components": [{"type": "ENERGY", "price": price, "step_size": 1}]}
        if start != end:
            element["restrictions"] = {"start_time": start, "end_time": end}
        elements.append(element)
    version = raw.get("tariff_version_details")
    version = version if isinstance(version, dict) else {}
    for field in ("session_fee", "min_total_cost", "max_total_cost"):
        if version.get(field) is not None:
            issues.add(f"tariff {raw['id']!r} {field} not read")
    record = {
        "id": raw["id"].strip(),
        "currency": raw.get("currency"),
        "elements": elements,
        "last_updated": made_at,
    }
    if version.get("overstay_fee"):
        grace = version.get("overstay_grace_period")
        start, end = version.get("overstay_fee_start_time"), version.get("overstay_fee_end_time")
        when = f" between {start} and {end}" if start and end and start != end else ""
        after = f"{grace} minutes after charging ends" if isinstance(grace, int) else "later"
        text = f"An overstay fee, not in the price shown, applies from {after}{when}."
        record["tariff_alt_text"] = [{"language": "en", "text": text}]
    return record


def ocpi_records(copy: dict[str, dict], issues: IssueLog) -> tuple[list[dict], list[dict]]:
    """The copy as OCPI 2.2.1 locations and tariffs."""
    made_at = copy["sites"]["made_at"]
    by_site = copy["stations"].get("by_site") or {}
    by_connector = copy["tariffs"].get("by_connector") or {}
    tariffs, tariff_ids = {}, {}
    for connector_id, raw in by_connector.items():
        if raw is None:
            continue
        try:
            record = ocpi_tariff(raw, made_at, issues)
        except ValueError as exc:
            issues.add(f"tariff of connector {connector_id!r} not used: {exc}")
            continue
        tariffs.setdefault(record["id"], record)
        tariff_ids[connector_id] = record["id"]
    locations = []
    for site in copy["sites"].get("items") or []:
        site_id = site.get("id") if isinstance(site, dict) else None
        try:
            locations.append(ocpi_location(site, by_site.get(site_id) or [], tariff_ids, made_at))
        except ValueError as exc:
            issues.add(f"site skipped: {exc}")
    return locations, list(tariffs.values())


# The daily run


def _as_read(record: Location | Tariff) -> Location | Tariff:
    """The record marked as read once from the operator's website, not from a feed."""
    provenance = record.provenance.model_copy(update={"method": "operator_website"})
    return record.model_copy(update={"provenance": provenance})


def fetch(
    config: OperatorConfig,
    client: PoliteClient,
    *,
    date_from: datetime | None = None,
    page_size: int | None = None,
    max_pages: int | None = None,
    progress: PageProgress = NO_PROGRESS,
) -> AdapterResult:
    """Read the copy in the repository. The client is never used: no request is made."""
    decision = config.map_copy
    if decision is None:
        raise FeedError(f"{config.id} has no map copy recorded by the owner")
    folder = ROOT / decision.folder
    copy = read_copy(folder)
    made_at = datetime.fromisoformat(copy["sites"]["made_at"].replace("Z", "+00:00"))
    issues = IssueLog()
    locations, tariffs = ocpi_records(copy, issues)
    modules = {
        "locations": ModuleFetch("locations", MAP_URL, locations, [], len(locations), True),
        "tariffs": ModuleFetch("tariffs", MAP_URL, tariffs, [], len(tariffs), True),
    }
    result = AdapterResult(config.id, made_at.astimezone(UTC), modules)
    convert_records(config, result, locations=locations, tariffs=tariffs, issues=issues)
    result.locations = [_as_read(location) for location in result.locations]
    result.tariffs = [_as_read(tariff) for tariff in result.tariffs]
    lines = issues.lines()
    lines.append(
        f"Read from a copy of Believ's public map made {made_at:%Y-%m-%d %H:%M} UTC; "
        "no request was made, and every charge point status is shown as unknown."
    )
    result.issues = lines
    return result

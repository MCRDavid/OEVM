"""Merge operator results and publish the files the map loads (blueprint task 7).

    uv run python -m pipeline.run --fixtures --publish build

writes, under build/data/:

- locations.geojson: one slim point per location, for the map and its filters. It holds
  no live status, because a daily snapshot would look current when it is not. Each kind
  of connector only says whether it was reported out of service in this fetch, so the
  map can offer to hide those; the map says the report is from the last daily fetch.
- loc/<shard>/<key>.json: everything about one location, its tariffs and the price of
  each connector as worded by pipeline/pricing.py. EVSE statuses carry their dates.
- manifest.json: when each operator was fetched, attribution, counts and file sizes.

Rules:
- Only operators switched on in the registry are published (their terms have been read).
- Locations whose coordinates are not in the UK (pipeline/geography.py, ADR 0017) are
  left off the map and counted.
  Operator data is not corrected, with one exception the owner decides per operator
  (swapped_coordinates in the operator file, ADR 0013): a point whose latitude and
  longitude are obviously the wrong way round is swapped back, and a longitude obviously
  missing its minus sign gets it back. The published point is kept in the detail file,
  and the map says so.
- When an operator's fetch fails, the map keeps showing its last good copy from the
  previous published files (`previous`), if that copy is at most MAX_KEPT_DAYS old and
  still valid. Its manifest entry says so and keeps the original fetch time; each
  location's detail file keeps its own fetched_at, so nothing looks newer than it is
  (ADR 0018).
- A connector's price comes from its own operator's tariffs, with one exception the
  owner decides per operator (tariffs_from in the operator file, ADR 0020): a tariff id
  that only a related operator's feed holds, matched exactly by pipeline.tariffs
  related_tariffs, and only when that operator was fetched in the same run. The detail
  file names the feed each such tariff came from, with its attribution.
- A tariff the owner names in zero_price_tariffs in the operator file (ADR 0022) shows
  "Price unknown" while its prices are all zero, instead of "Free". The tariff itself is
  published unchanged in the detail file.
- Where the owner has recorded vat_not_stated in an operator file (ADR 0003, amended 22
  October 2026), VAT at its rate is added to that operator's prices that give no VAT
  figure, wherever its tariffs are used, and the price text says the project added it.
  The tariffs themselves are published unchanged in the detail file. A kept copy written
  before a decision keeps the prices it was written with until the next good fetch.
  Where the owner has recorded vat_in_price instead (ADR 0003, amended 23 October 2026),
  the VAT that operator's feed states is read as already in its prices. Where the owner
  has recorded vat_unstated_in_price (ADR 0003, amended 2 December 2026), that operator's
  prices that give no VAT figure are read as already including VAT, as published.
- Where the owner has recorded own_feed_over_copies in an operator's file (ADR 0027) and
  that operator's own locations are on the map, the locations a named operator's feed
  sends under its country and party codes (or the codes the decision names for the
  copies) are left off, counted in the manifest and
  listed on the feed health page. Nothing in either feed is changed.
- Where the owner has recorded own_sites_over_old_records (ADR 0037), each location the
  decision names in the other operator's feed is left off while the location it is paired
  with, by exact id, is on the map from this operator's feed. It is counted and listed the
  same way, and nothing in either feed is changed.
- A location whose name marks it private or restricted (pipeline/access.py, ADR 0023)
  carries those words in the map file, and one where every charge point is marked for
  taxis only (by the owner's decision in the operator file) is flagged, so the map can
  hide them unless the visitor asks. They are published unchanged otherwise.
- Each kind of connector carries the label drawn above the location's point on the map:
  the lowest price per kWh among every tariff it lists, worded by pipeline/pricing.py
  (ADR 0026). The map picks the lowest among the connectors that match the visitor's
  filters, and compares it with the plans they ticked.
- An operator whose data is a copy it sent rather than a feed (sent_copy in the operator
  file, ADR 0029) is published from that copy on every run. Its detail files and manifest
  entry say so and carry the time the operator made the copy, and every charge point
  status is unknown (adapters/sent_copy.py), so nothing looks newer than it is.
- Every file is validated against schema/published.py before it is written.
- The committed site/ folder is never written to; the deploy step copies site/ and adds
  this output.
"""

import gzip
import hashlib
import json
import shutil
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from types import MappingProxyType

from adapters.ocpi_221 import AdapterResult
from adapters.sent_copy import CHANNEL_WORDS, folder_url
from pipeline.access import private_words
from pipeline.geography import place_in_uk
from pipeline.health import in_uk
from pipeline.plans import load_providers
from pipeline.pricing import (
    VAT_IN_PRICE,
    VAT_UNSTATED_IN_PRICE,
    VatReading,
    location_summary,
    plan_fee_text,
    plan_label,
    plan_price_text,
    vat_footnote,
)
from pipeline.registry import ROOT
from pipeline.tariffs import (
    ConnectorPrice,
    TariffOption,
    price_locations,
    related_tariffs,
    site_tariffs,
    tariff_parts,
    withheld_free_tariffs,
)
from schema.models import Connector, Coordinates, Location, Tariff
from schema.operator import UK_POSTCODE, OperatorConfig
from schema.provider import CheaperDirect, Plan, ProviderFile
from schema.published import (
    CheaperOut,
    ConnectorPriceOut,
    ConnectorSummary,
    CoordinatesCorrection,
    FileEntry,
    LocationDetail,
    Manifest,
    MapFeature,
    MapLayer,
    MapProperties,
    OperatorEntry,
    PlanOut,
    PlansFile,
    PointGeometry,
    SentCopyNote,
    TariffOptionOut,
    TariffSource,
    WeekBand,
    WithheldOut,
)

SWAP_NOTE = (
    "The operator published this location's latitude and longitude the wrong way round, "
    "which put it outside the UK. This map shows it with the two swapped back; the "
    "operator's own figures are latitude {lat} and longitude {lon}."
)

SIGN_NOTE = (
    "The operator published this location's longitude without its minus sign, which put it "
    "outside the UK. This map shows it with the minus sign added; the operator's own "
    "figures are latitude {lat} and longitude {lon}."
)

NAMED_SIGN_NOTE = (
    "The operator published this location's longitude without its minus sign, which put it "
    "east of the Greenwich meridian, away from the place its postcode names. This map shows "
    "it with the minus sign added, by the repository owner's decision for this location; "
    "the operator's own figures are latitude {lat} and longitude {lon}."
)

RELATED_NOTE = (
    "{own}'s feed names {count} for this location by {ids} that only {other}'s tariff data "
    "holds. The two networks are related (see the transparency page), so {they} {are} "
    "shown as {other} published {them}, matched by exact id and never by name."
)

SENT_COPY_NOTE = (
    "{name} sent this data{how} on {received}, in files made {made}. This map shows that "
    "copy as sent, by the repository owner's decision of {decided}, while no address to "
    "fetch {name}'s data from is known. It is not updated, so details and prices may have "
    "changed since, and charge point status is not shown."
)

LICENCE_NOTE = (
    "Charge point data belongs to each operator and is used in line with the Open "
    "Government Licence v3.0, or under the licence an operator's statement names, with the "
    "attribution statements listed here. This project's Apache-2.0 licence covers its code "
    "only. Check prices and availability at the charger."
)


def _day(value) -> str:
    return f"{value.day} {value:%B %Y}"


def sent_copy_note(config: OperatorConfig) -> SentCopyNote | None:
    """What a sent copy is and why it is shown (ADR 0029), or None for a fetched feed."""
    copy = config.sent_copy
    if copy is None:
        return None
    made_at = copy.made_at.astimezone(UTC)
    made = (
        f"at {made_at:%H:%M} UTC that day"
        if made_at.date() == copy.received
        else f"on {_day(made_at)} at {made_at:%H:%M} UTC"
    )
    return SentCopyNote(
        received=copy.received,
        made_at=made_at,
        channel=copy.channel,
        note=SENT_COPY_NOTE.format(
            name=config.display_name,
            how=CHANNEL_WORDS[copy.channel],
            received=_day(copy.received),
            made=made,
            decided=_day(copy.decided),
        ),
        files_url=folder_url(copy.locations),
    )


# The oldest last good copy shown for an operator whose fetch failed (ADR 0018).
MAX_KEPT_DAYS = 7


# Connectors' prices through the week, by id (ADR 0026).
Schedules = dict[str, list[WeekBand]]


class PublishError(Exception):
    """The results cannot be published as they are."""


@dataclass
class Published:
    manifest: Manifest
    report: list[str]
    # Operators whose fetch failed and whose last good copy is shown, with its fetch time.
    kept: dict[str, datetime] = field(default_factory=dict)


@dataclass
class KeptCopy:
    """An operator's last good copy from the previous published files."""

    operator_id: str
    entry: OperatorEntry
    features: list[MapFeature]
    details: dict[str, bytes]
    # The prices through the week its features name (ADR 0026).
    schedules: Schedules = field(default_factory=dict)


def last_good_copy(
    previous: Path, operator_id: str, config: OperatorConfig, now: datetime
) -> tuple[KeptCopy | None, str]:
    """The operator's copy in the previous published files under previous/data, and why
    not when there is none to keep. The copy is checked against today's models."""
    data = previous / "data"
    try:
        manifest = Manifest.model_validate_json((data / "manifest.json").read_bytes())
        entry = manifest.operators.get(operator_id)
        if entry is None:
            return None, "the previous files have no copy"
        if entry.mode != "live":
            return None, "the previous copy is not from a live fetch"
        if now - entry.fetched_at > timedelta(days=MAX_KEPT_DAYS):
            return None, f"the previous copy is more than {MAX_KEPT_DAYS} days old"
        layer = MapLayer.model_validate_json((data / "locations.geojson").read_bytes())
        features = [f for f in layer.features if f.properties.op == operator_id]
        details = {}
        for feature in features:
            key = feature.properties.key
            blob = (data / "loc" / key[:2] / f"{key}.json").read_bytes()
            detail = LocationDetail.model_validate_json(blob)
            if detail.location.provenance.source_id != operator_id:
                return None, f"the previous detail file {key} is not this operator's"
            details[key] = blob
    except FileNotFoundError as exc:
        return None, f"the previous files are missing {Path(exc.filename).name}"
    except ValueError as exc:  # pydantic's ValidationError is a ValueError
        return None, f"the previous files are not valid today: {str(exc).splitlines()[0]}"
    if len(features) != entry.mapped:
        return None, "the previous files do not match their manifest"
    named = {c.sch for f in features for c in f.properties.cons if c.sch is not None}
    if not named <= layer.schedules.keys():
        return None, "the previous files name prices through the week they do not hold"
    schedules = {i: layer.schedules[i] for i in sorted(named)}
    attribution = " ".join(str(config.attribution).split())
    entry = entry.model_copy(update={"kept_from_previous": True, "attribution": attribution})
    return KeptCopy(operator_id, entry, features, details, schedules), ""


def location_key(location_id: str) -> str:
    """A short, file-safe name for a location's detail file. Ids may contain spaces."""
    return hashlib.sha256(location_id.encode("utf-8")).hexdigest()[:16]


def _pence(amount: Decimal) -> float:
    return float((amount * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


MAP_PRICE = {"free_confirmed": "free", "priced": "priced", "unknown": "unknown"}


def _sortable(value: float | None) -> float:
    """None sorts before every real value and never equals one."""
    return -1.0 if value is None else value


# OCPI 2.2.1 EVSE statuses under which a charge point cannot be used. "blocked" (a parked
# car, for example) and "unknown" are not counted.
OUT_OF_SERVICE = frozenset({"out_of_order", "inoperative", "planned", "removed"})


def _current(power_type: str) -> str | None:
    """'ac' or 'dc' for the map, from the connector's OCPI 2.2.1 power_type."""
    if power_type == "dc":
        return "dc"
    return "ac" if power_type.startswith("ac_") else None


# For each operator id, the plans whose price is for some of its chargers only, as (plan
# id, OCPI ids of those chargers' tariffs) (charger_tariffs, ADR 0016).
ChargerPlans = Mapping[str, list[tuple[str, frozenset[str]]]]


def _fixed_price(plan: Plan) -> bool:
    """Whether a plan's price can be compared at a site: a fixed price per kWh including
    VAT, for all of a network's chargers or for those whose tariffs charger_tariffs names."""
    return (
        plan.price_per_kwh is not None
        and bool(plan.includes_vat)
        and (not plan.only_at_some_chargers or plan.charger_tariffs is not None)
    )


def charger_plans(providers: Mapping[str, ProviderFile]) -> ChargerPlans:
    """The plans for some chargers only that name their chargers' tariffs, by operator id
    (owner's request, 28 November 2026; ADR 0016)."""
    found: defaultdict[str, list[tuple[str, frozenset[str]]]] = defaultdict(list)
    for provider in providers.values():
        for plan in provider.plans:
            if plan.charger_tariffs is None or not _fixed_price(plan):
                continue
            ids = frozenset(plan.charger_tariffs.tariff_ids)
            for operator_id in plan.operator_ids:
                found[operator_id].append((f"{provider.id}.{plan.id}", ids))
    return MappingProxyType(dict(found))


def _plans_for(connector: Connector, operator_id: str, plans: ChargerPlans) -> list[str] | None:
    """Ids of the plans for some chargers only whose tariffs this connector lists in its
    operator's own feed, matched by exact OCPI id. None when there are none."""
    listed = {
        parts[2]
        for tariff_id in connector.tariff_ids
        if tariff_id.startswith(f"{operator_id}:") and (parts := tariff_parts(tariff_id))
    }
    ids = sorted(plan_id for plan_id, tariffs in plans.get(operator_id, ()) if listed & tariffs)
    return ids or None


def week_schedule(price: ConnectorPrice) -> tuple[str, list[WeekBand]] | None:
    """The connector's prices through the week as the layer's schedules hold them, and
    their id: the start of a hash of the bands, so connectors with the same prices share
    one entry. None when the connector has no week (tariffs.week_bands)."""
    if price.week is None:
        return None
    bands: list[WeekBand] = [
        (
            band.start,
            None if band.lowest is None else _pence(band.lowest),
            band.lowest_vat,
            band.label,
            None if band.highest is None else _pence(band.highest),
        )
        for band in price.week
    ]
    digest = hashlib.sha256(json.dumps(bands, separators=(",", ":")).encode()).hexdigest()
    return digest[:10], bands


def _connector_summary(
    connector: Connector,
    price: ConnectorPrice,
    status: str,
    plans: list[str] | None = None,
    schedules: Schedules | None = None,
) -> ConnectorSummary:
    with_vat = price.state == "priced" and price.includes_vat and price.energy_high is not None
    schedule = week_schedule(price)
    if schedule is not None and schedules is not None:
        schedules[schedule[0]] = schedule[1]
    return ConnectorSummary(
        std=connector.standard,
        kw=connector.max_kw,
        cur=_current(connector.power_type),
        price=MAP_PRICE[price.state],
        ppk=_pence(price.energy_high) if with_vat else None,
        out=status in OUT_OF_SERVICE,
        low=None if price.lowest is None else _pence(price.lowest),
        lvat=None if price.lowest is None else price.lowest_vat,
        lvar=None if price.lowest is None else price.lowest_varies,
        lt=price.label,
        sch=None if schedule is None else schedule[0],
        plans=plans,
    )


def map_properties(
    location: Location,
    prices: list[ConnectorPrice],
    key: str,
    plans: ChargerPlans = MappingProxyType({}),
    schedules: Schedules | None = None,
) -> MapProperties:
    """The slim properties of one location. prices holds one entry per connector, in the
    order price_locations gives them; plans comes from charger_plans. The connectors'
    prices through the week are added to `schedules`, by the id each connector names."""
    connectors = [c for evse in location.evses for c in evse.connectors]
    statuses = [evse.status for evse in location.evses for _ in evse.connectors]
    if len(prices) != len(connectors):
        raise PublishError(f"{location.id}: expected a price for each connector")
    powers = [c.max_kw for c in connectors if c.max_kw is not None]
    states = {p.state for p in prices}
    summaries = {
        (
            s.std,
            _sortable(s.kw),
            s.cur or "",
            s.price,
            _sortable(s.ppk),
            s.out,
            _sortable(s.low),
            s.lt or "",
            s.sch or "",
            tuple(s.plans or ()),
        ): s
        for s in (
            _connector_summary(
                c, p, st, _plans_for(c, location.provenance.source_id, plans), schedules
            )
            for c, p, st in zip(connectors, prices, statuses, strict=True)
        )
    }
    return MapProperties(
        id=location.id,
        key=key,
        op=location.provenance.source_id,
        name=location.name,
        kw=max(powers) if powers else None,
        plugs=sorted({c.standard for c in connectors}),
        evses=len(location.evses),
        price=(
            "free"
            if states == {"free_confirmed"}
            else ("priced" if "priced" in states else "unknown")
        ),
        pt=location_summary(prices),
        cons=[summaries[k] for k in sorted(summaries)],
        taxi=bool(location.evses)
        and all("taxis_only" in e.parking_restrictions for e in location.evses),
    )


def _price_out(price: ConnectorPrice) -> ConnectorPriceOut:
    return ConnectorPriceOut(
        evse_uid=price.evse_uid,
        connector_id=price.connector_id,
        state=price.state,
        text=price.text,
        reason=price.reason,
        indicative=price.indicative,
        tariff_ids=price.tariff_ids,
        unresolved_ids=price.unresolved_ids,
    )


def _option_out(option: TariffOption, published_by: str | None = None) -> TariffOptionOut:
    low, high = option.energy_low, option.energy_high
    return TariffOptionOut(
        tariff_id=option.tariff_id,
        name=option.name,
        original_name=option.original_name,
        kind=option.kind,
        state=option.state,
        text=option.text,
        reason=option.reason,
        varies=option.varies,
        connectors=option.connectors,
        ppk_low=None if low is None else _pence(low),
        ppk_high=None if high is None else _pence(high),
        includes_vat=option.includes_vat if low is not None else None,
        published_by=published_by,
    )


def _tariff_sources(
    operator_id: str,
    found: list[Tariff],
    operators: dict[str, OperatorConfig],
    fetched: dict[str, datetime],
) -> list[TariffSource]:
    """One entry per related operator whose tariffs are listed at a location."""
    by_source: dict[str, list[Tariff]] = defaultdict(list)
    for tariff in found:
        by_source[tariff.provenance.source_id].append(tariff)
    sources = []
    for source_id, tariffs in sorted(by_source.items()):
        other = operators[source_id]
        count = len(tariffs)
        sources.append(
            TariffSource(
                name=other.display_name,
                note=RELATED_NOTE.format(
                    own=operators[operator_id].display_name,
                    other=other.display_name,
                    count="1 tariff" if count == 1 else f"{count} tariffs",
                    ids="an id" if count == 1 else "ids",
                    they="it" if count == 1 else "they",
                    are="is" if count == 1 else "are",
                    them="it" if count == 1 else "them",
                ),
                attribution=" ".join(str(other.attribution).split()),
                source_url=str(tariffs[0].provenance.source_url),
                licence=other.licence.name,
                licence_url=other.licence.url,
                fetched_at=fetched[source_id],
            )
        )
    return sources


PLANS_NOTE = (
    "Copied by hand from each provider's own published pages, on the date shown with each "
    "plan, and only where the provider's terms allow reuse. Plans and prices change often: "
    "check with the provider before signing up."
)


def cheaper_out(entry: CheaperDirect) -> CheaperOut:
    """How a site's details say that paying an operator directly is cheaper, in this
    project's words, without the price and quoting nothing from the provider's page
    (owner's decisions, 15 November 2026; ADR 0034). The details add whose website said so
    and when it was last checked."""
    fee = "A subscription fee applies." if entry.needs_subscription else "No subscription needed."
    return CheaperOut(
        headline=f"Cheaper {entry.pay_by}",
        text=" ".join(filter(None, [f"than {entry.cheaper_than}.", fee, entry.conditions])),
        only_where_dc=entry.only_where_dc,
        source_url=entry.source.url,
        checked=entry.source.checked,
    )


def plans_file(
    operators: dict[str, OperatorConfig],
    generated_at: datetime,
    providers: Mapping[str, ProviderFile] | None = None,
) -> PlansFile:
    """Every listed plan, for the map's plan list, details and calculator, and the
    operators whose terms keep their own plans off the map, so the details of their
    locations can say so (owner's request, 30 October 2026; ADR 0016)."""
    plans = []
    withheld = []
    if providers is None:
        providers = load_providers(operator_ids=set(operators))
    for provider in providers.values():
        if provider.own_networks and provider.terms.reuse in ("forbidden", "personal_use_only"):
            withheld.append(
                WithheldOut(
                    provider=provider.name,
                    operator_ids=provider.own_networks,
                    website=provider.website,
                    terms_url=provider.terms.url,
                    cheaper=[cheaper_out(entry) for entry in provider.cheaper_direct],
                )
            )
        attribution = provider.terms.attribution if provider.terms.reuse == "attribution" else None
        for plan in provider.plans:
            # A price for some of a network's chargers only is compared at a site only where
            # the plan names those chargers' tariffs, as the map cannot tell them apart
            # otherwise.
            fixed = _fixed_price(plan)
            plans.append(
                PlanOut(
                    id=f"{provider.id}.{plan.id}",
                    provider=provider.name,
                    provider_kind=provider.kind,
                    name=plan.name,
                    pay_by=plan.pay_by,
                    fee_text=plan_fee_text(plan.monthly_fee),
                    price_text=plan_price_text(
                        plan.price_per_kwh,
                        plan.discount_percent,
                        plan.discount_of,
                        plan.includes_vat,
                    ),
                    monthly_fee=None if plan.monthly_fee is None else float(plan.monthly_fee),
                    ppk=_pence(plan.price_per_kwh) if fixed else None,
                    label=plan_label(plan.price_per_kwh, plan.includes_vat, plan.only_at_some_times)
                    if fixed
                    else None,
                    only_at_some_times=plan.only_at_some_times,
                    charger_tariffs=(
                        plan.charger_tariffs.tariff_ids if plan.charger_tariffs and fixed else []
                    ),
                    discount_percent=(
                        None if plan.discount_percent is None else float(plan.discount_percent)
                    ),
                    networks=plan.networks,
                    operator_ids=plan.operator_ids,
                    conditions=plan.conditions,
                    needs_testing=plan.needs_testing,
                    fee_note=plan.fee_note,
                    attribution=attribution,
                    source_url=plan.source.url,
                    checked=plan.source.checked,
                )
            )
    return PlansFile(generated_at=generated_at, note=PLANS_NOTE, plans=plans, withheld=withheld)


def _dump(model, *, indent: int | None = None) -> bytes:
    data = model.model_dump(mode="json")
    separators = None if indent else (",", ":")
    text = json.dumps(data, ensure_ascii=False, indent=indent, separators=separators)
    return (text + "\n").encode("utf-8")


def _validated(model: type, blob: bytes) -> bytes:
    """blob, after checking that the exact bytes to be written read back as a valid model."""
    model.model_validate_json(blob)
    return blob


def _size(path: str, blobs: list[bytes]) -> FileEntry:
    return FileEntry(
        path=path,
        files=len(blobs),
        bytes=sum(len(b) for b in blobs),
        gzip_bytes=sum(len(gzip.compress(b, mtime=0)) for b in blobs),
    )


def swapped_back(location: Location, config: OperatorConfig) -> Location | None:
    """The location with latitude and longitude swapped, if the owner allows it for this
    operator and the swap is obvious: the published point is outside the UK, the swapped
    point is inside it, the country is GBR and the postcode is a UK postcode."""
    if config.swapped_coordinates is None or in_uk(location):
        return None
    postcode = (location.address.postal_code or "").strip()
    if location.address.country != "GBR" or not UK_POSTCODE.match(postcode):
        return None
    published = location.coordinates
    try:
        swapped = Coordinates(latitude=published.longitude, longitude=published.latitude)
    except ValueError:
        return None
    moved = location.model_copy(update={"coordinates": swapped})
    return moved if in_uk(moved) else None


def sign_restored(location: Location, config: OperatorConfig) -> Location | None:
    """The location with a minus sign added to its longitude, if the owner allows it for
    this operator and the missing sign is obvious: the published longitude is positive and
    the point is outside the UK, the same point west of the Greenwich meridian is on the
    UK's land or within 2 km of its coast (the wider reach for small islands is not used
    here), the country is GBR, and the postcode is a UK postcode or none is given (such
    as "N/A"). A location with a postcode from another country is never moved."""
    if config.swapped_coordinates is None or in_uk(location):
        return None
    postcode = (location.address.postal_code or "").strip()
    has_postcode = any(c.isdigit() for c in postcode)
    if location.address.country != "GBR" or (has_postcode and not UK_POSTCODE.match(postcode)):
        return None
    published = location.coordinates
    if published.longitude <= 0:
        return None
    if not place_in_uk(published.latitude, -published.longitude):
        return None
    flipped = Coordinates(latitude=published.latitude, longitude=-published.longitude)
    return location.model_copy(update={"coordinates": flipped})


def named_sign_restored(location: Location, config: OperatorConfig) -> Location | None:
    """The location with a minus sign added to its longitude, if the owner names it in
    swapped_coordinates.sign_missing: its point as published is inside the UK, so no check
    can see the mistake. Only while the feed still sends the postcode the owner recorded
    and a positive longitude, and the point west of the Greenwich meridian is on the UK's
    land or within 2 km of its coast."""
    decision = config.swapped_coordinates
    if decision is None or not decision.sign_missing:
        return None
    ocpi_id = location.id.split(":", 3)[-1]
    named = next((n for n in decision.sign_missing if n.id == ocpi_id), None)
    if named is None:
        return None
    postcode = (location.address.postal_code or "").strip()
    if postcode.replace(" ", "").upper() != named.postal_code.replace(" ", "").upper():
        return None
    published = location.coordinates
    if published.longitude <= 0 or not place_in_uk(published.latitude, -published.longitude):
        return None
    flipped = Coordinates(latitude=published.latitude, longitude=-published.longitude)
    return location.model_copy(update={"coordinates": flipped})


def corrected_coordinates(
    location: Location, config: OperatorConfig
) -> tuple[Location, CoordinatesCorrection] | None:
    """The location moved back into the UK and a note saying how, or None if neither an
    obvious swap nor an obviously missing minus sign explains why it is outside. A location
    inside the UK is moved only if the owner named it (named_sign_restored)."""
    published = location.coordinates
    figures = {"lat": published.latitude, "lon": published.longitude}
    if in_uk(location):
        corrections = ((named_sign_restored, NAMED_SIGN_NOTE),)
    else:
        corrections = ((swapped_back, SWAP_NOTE), (sign_restored, SIGN_NOTE))
    for correct, note in corrections:
        moved = correct(location, config)
        if moved is not None:
            return moved, CoordinatesCorrection(published=published, note=note.format(**figures))
    return None


def _own_feeds_over_copies(
    features: list[MapFeature],
    details: dict[str, bytes],
    entries: dict[str, OperatorEntry],
    operators: dict[str, OperatorConfig],
) -> list[MapFeature]:
    """The features without the copies another operator's feed sends of an operator whose
    own locations are on the map, where that operator's file records own_feed_over_copies
    (ADR 0027). A copy is a location the named operator sends under the owner's country
    and party codes, or the codes the decision names for the copies. Their detail files are
    dropped and each is counted in its entry."""
    on_map = {f.properties.op for f in features}
    for owner_id, config in sorted(operators.items()):
        decision = config.own_feed_over_copies
        if decision is None or not config.enabled or owner_id not in on_map:
            continue
        for other in decision.operators:
            country, party = decision.copies_codes(config.ocpi_country_code, config.ocpi_party_id)
            prefix = f"{other}:{country}:{party}:"
            copies = [
                f
                for f in features
                if f.properties.op == other and f.properties.id.startswith(prefix)
            ]
            if not copies:
                continue
            ids = {f.properties.id for f in copies}
            features = [f for f in features if f.properties.id not in ids]
            for feature in copies:
                details.pop(feature.properties.key, None)
            entry = entries[other]
            entries[other] = entry.model_copy(
                update={
                    "mapped": entry.mapped - len(copies),
                    "replaced": entry.replaced + len(copies),
                    "replaced_ids": sorted({*entry.replaced_ids, *ids}),
                    "replaced_by": entry.replaced_by
                    | {owner_id: entry.replaced_by.get(owner_id, 0) + len(copies)},
                }
            )
    return features


def _own_sites_over_old_records(
    features: list[MapFeature],
    details: dict[str, bytes],
    entries: dict[str, OperatorEntry],
    operators: dict[str, OperatorConfig],
) -> list[MapFeature]:
    """The features without another operator's older records of an operator's locations,
    where that operator's file records own_sites_over_old_records (ADR 0037). Each older
    record is named by its exact id and paired with the operator's own location at the same
    place; it is left off only while that own location is on the map. Their detail files are
    dropped and each is counted in its feed's entry, as for copies (ADR 0027)."""
    on_map = {f.properties.id for f in features}
    for owner_id, config in sorted(operators.items()):
        decision = config.own_sites_over_old_records
        if decision is None or not config.enabled or decision.operator not in operators:
            continue
        other = operators[decision.operator]
        own_prefix = f"{owner_id}:{config.ocpi_country_code}:{config.ocpi_party_id}:"
        old_prefix = f"{other.id}:{other.ocpi_country_code}:{other.ocpi_party_id}:"
        ids = {
            old_prefix + old
            for old, own in decision.locations.items()
            if own_prefix + own in on_map and old_prefix + old in on_map
        }
        if not ids:
            continue
        old = [f for f in features if f.properties.id in ids]
        features = [f for f in features if f.properties.id not in ids]
        for feature in old:
            details.pop(feature.properties.key, None)
        entry = entries[other.id]
        entries[other.id] = entry.model_copy(
            update={
                "mapped": entry.mapped - len(old),
                "replaced": entry.replaced + len(old),
                "replaced_ids": sorted({*entry.replaced_ids, *ids}),
                "replaced_by": entry.replaced_by
                | {owner_id: entry.replaced_by.get(owner_id, 0) + len(old)},
            }
        )
    return features


def related_for(
    config: OperatorConfig, result: AdapterResult, fetched: dict[str, list[Tariff]]
) -> dict[str, Tariff]:
    """Tariffs from related operators' feeds for the connectors in `result`, keyed by the id
    each connector names, where the owner has recorded tariffs_from (ADR 0020). Only the
    operators it names that were fetched in this run (`fetched`: tariffs by operator id) are
    searched, because a kept copy holds no tariffs. Empty without the owner's decision."""
    if config.tariffs_from is None:
        return {}
    others = {i: fetched[i] for i in config.tariffs_from.operators if i in fetched}
    return related_tariffs(result.locations, result.tariffs, others)


def publish(
    results: list[AdapterResult],
    operators: dict[str, OperatorConfig],
    out_dir: Path,
    *,
    mode: str,
    generated_at: datetime,
    kept: list[KeptCopy] = (),
) -> Published:
    """Merge the results, and any last good copies kept for operators whose fetch failed,
    validate every file and write them under out_dir/data."""
    if out_dir.resolve() == (ROOT / "site").resolve():
        raise PublishError("publish to a build folder, not the committed site/ folder")
    for result in results:
        if result.statuses_only:
            # A status refresh read no tariffs, so it would publish every price as unknown.
            raise PublishError(f"{result.operator_id}: a status refresh is never published")
    features: list[MapFeature] = []
    details: dict[str, bytes] = {}
    entries: dict[str, OperatorEntry] = {}
    attribution: list[str] = []
    fresh = {r.operator_id for r in results}
    fresh_tariffs = {r.operator_id: r.tariffs for r in results}
    fetched = {r.operator_id: r.fetched_at for r in results}
    added_vat: dict[str, VatReading] = {
        i: config.vat_not_stated.add_percent
        for i, config in operators.items()
        if config.vat_not_stated is not None
    }
    added_vat |= {i: VAT_IN_PRICE for i, config in operators.items() if config.vat_in_price}
    added_vat |= {
        i: VAT_UNSTATED_IN_PRICE for i, config in operators.items() if config.vat_unstated_in_price
    }
    providers = load_providers(operator_ids=set(operators))
    plans_by_tariff = charger_plans(providers)
    schedules: Schedules = {}
    for copy in sorted(kept, key=lambda c: c.operator_id):
        config = operators.get(copy.operator_id)
        if config is None or not config.enabled or config.licence is None:
            raise PublishError(f"{copy.operator_id} is not switched on in the registry")
        if copy.operator_id in fresh:
            raise PublishError(f"{copy.operator_id} has both a fresh fetch and a kept copy")
        for key, blob in copy.details.items():
            if key in details:
                raise PublishError(f"two locations share the detail file name {key}")
            details[key] = blob
        features.extend(copy.features)
        schedules |= copy.schedules
        entries[copy.operator_id] = copy.entry
    for result in sorted(results, key=lambda r: r.operator_id):
        config = operators.get(result.operator_id)
        if config is None or not config.enabled or config.licence is None:
            raise PublishError(f"{result.operator_id} is not switched on in the registry")
        attribution.append(" ".join(str(config.attribution).split()))
        related = related_for(config, result, fresh_tariffs)
        sent_copy = sent_copy_note(config)
        withheld: frozenset[str] = frozenset()
        if config.zero_price_tariffs is not None:
            ids = config.zero_price_tariffs.tariff_ids
            withheld = withheld_free_tariffs(result.tariffs, ids)
        by_location: dict[str, list[ConnectorPrice]] = defaultdict(list)
        priced_from_related = 0
        for price in price_locations(
            result.locations, result.tariffs, related, withheld, added_vat
        ):
            by_location[price.location_id].append(price)
            own = f"{result.operator_id}:"
            priced_from_related += any(not i.startswith(own) for i in price.tariff_ids)
        tariffs = {t.id: t for t in result.tariffs}
        tariffs |= related | {t.id: t for t in related.values()}
        mapped, not_mapped, corrected = 0, [], []
        for location in sorted(result.locations, key=lambda loc: loc.id):
            correction = None
            fixed = corrected_coordinates(location, config)
            if fixed is None and not in_uk(location):
                not_mapped.append(location.id)
                continue
            if fixed is not None:
                location, correction = fixed
                corrected.append(location.id)
            key = location_key(location.id)
            if key in details:
                raise PublishError(f"two locations share the detail file name {key}")
            prices = by_location[location.id]
            site = site_tariffs(location, tariffs, withheld, added_vat)
            listed = sorted(o.tariff_id for o in site.options if o.tariff_id in tariffs)
            found = [tariffs[i] for i in listed]
            elsewhere = [t for t in found if t.provenance.source_id != result.operator_id]
            published_by = {t.id: operators[t.provenance.source_id].display_name for t in elsewhere}
            detail = LocationDetail(
                location=location,
                coordinates_corrected=correction,
                tariffs=found,
                prices=[_price_out(p) for p in prices],
                tariff_options=[
                    _option_out(o, published_by.get(o.tariff_id)) for o in site.options
                ],
                tariff_comparison=site.comparison,
                vat_note=vat_footnote(o.vat_added for o in site.options),
                tariff_sources=_tariff_sources(result.operator_id, elsewhere, operators, fetched),
                attribution=attribution[-1],
                licence=config.licence.name,
                licence_url=config.licence.url,
                fetched_at=result.fetched_at,
                sent_copy=sent_copy,
            )
            details[key] = _validated(LocationDetail, _dump(detail))
            coordinates = (
                round(location.coordinates.longitude, 6),
                round(location.coordinates.latitude, 6),
            )
            features.append(
                MapFeature(
                    geometry=PointGeometry(coordinates=coordinates),
                    properties=map_properties(location, prices, key, plans_by_tariff, schedules),
                )
            )
            mapped += 1
        entries[result.operator_id] = OperatorEntry(
            name=config.display_name,
            fetched_at=result.fetched_at,
            mode=mode,
            complete=result.complete,
            mapped=mapped,
            not_mapped=len(not_mapped),
            not_mapped_ids=not_mapped,
            corrected=len(corrected),
            corrected_ids=corrected,
            tariffs=len(result.tariffs),
            priced_from_related=priced_from_related,
            attribution=attribution[-1],
            licence=config.licence.name,
            licence_url=config.licence.url,
            sent_copy=sent_copy,
        )

    features = _own_feeds_over_copies(features, details, entries, operators)
    features = _own_sites_over_old_records(features, details, entries, operators)

    # Kept copies too, so every location is checked against today's phrases (ADR 0023).
    private: dict[str, int] = defaultdict(int)
    for feature in features:
        feature.properties.priv = private_words(feature.properties.name)
        private[feature.properties.op] += bool(feature.properties.priv or feature.properties.taxi)
    entries = {i: e.model_copy(update={"private": private[i]}) for i, e in entries.items()}
    features.sort(key=lambda f: (f.properties.op, f.properties.id))
    named = {c.sch for f in features for c in f.properties.cons if c.sch is not None}
    layer = MapLayer(
        generated_at=generated_at,
        attribution=[entries[i].attribution for i in sorted(entries)],
        licence_note=LICENCE_NOTE,
        features=features,
        schedules={i: schedules[i] for i in sorted(named)},
    )
    layer_bytes = _validated(MapLayer, _dump(layer))
    files = [_size("data/locations.geojson", [layer_bytes])]
    if details:
        files.append(_size("data/loc/", list(details.values())))
    plans_bytes = _validated(PlansFile, _dump(plans_file(operators, generated_at, providers)))
    files.append(_size("data/plans.json", [plans_bytes]))
    entries = dict(sorted(entries.items()))
    manifest = Manifest(generated_at=generated_at, operators=entries, files=files)

    data = out_dir / "data"
    shutil.rmtree(data / "loc", ignore_errors=True)  # no detail file outlives its location
    data.mkdir(parents=True, exist_ok=True)
    (data / "locations.geojson").write_bytes(layer_bytes)
    for key, blob in details.items():
        path = data / "loc" / key[:2] / f"{key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
    (data / "plans.json").write_bytes(plans_bytes)
    (data / "manifest.json").write_bytes(_validated(Manifest, _dump(manifest, indent=2)))

    report = [f"published to {data}:"]
    for entry in files:
        report.append(
            f"  {entry.path}: {entry.files} file(s), {entry.bytes:,} bytes "
            f"({entry.gzip_bytes:,} gzipped)"
        )
    for operator_id, entry in entries.items():
        left_off = f", {entry.not_mapped} left off (outside the UK)" if entry.not_mapped else ""
        swapped = f", {entry.corrected} with coordinates corrected" if entry.corrected else ""
        related = (
            f", {entry.priced_from_related} connectors priced from a related operator's tariffs"
            if entry.priced_from_related
            else ""
        )
        hidden = (
            f", {entry.private} private or taxis only (hidden unless asked)"
            if entry.private
            else ""
        )
        last_good = (
            f", from its last good copy fetched {entry.fetched_at:%Y-%m-%d %H:%M} UTC"
            if entry.kept_from_previous
            else ""
        )
        sent = (
            f", from a copy it sent, made {entry.fetched_at:%Y-%m-%d %H:%M} UTC"
            if entry.sent_copy
            else ""
        )
        copies = (
            f", {entry.replaced} left off as copies of "
            + " and ".join(f"{owner}'s" for owner in sorted(entry.replaced_by))
            + (" own feed" if len(entry.replaced_by) == 1 else " own feeds")
            if entry.replaced
            else ""
        )
        report.append(
            f"  {operator_id}: {entry.mapped} locations mapped{left_off}{swapped}{related}"
            f"{hidden}{copies}{last_good}{sent}"
        )
    kept_at = {c.operator_id: c.entry.fetched_at for c in kept}
    return Published(manifest=manifest, report=report, kept=kept_at)

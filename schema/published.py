"""Models for the files the pipeline publishes for the map (blueprint task 7).

- data/locations.geojson: one slim point per location, for the map and its filters.
- data/loc/<shard>/<key>.json: everything about one location, loaded on click.
- data/manifest.json: when each operator was fetched, attribution, counts and file sizes.
- data/status.json: feed health for each operator, with a 30-day history.
- data/plans.json: charging plans copied from providers' own pages (providers/*.yaml).

Every file is validated against these models before it is written, and their JSON Schema
is exported to schema/json/ so the front end and CI can check the files too.
"""

import datetime as dt
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field

from schema.models import Coordinates, Location, PriceState, RecordId, SourceId, Tariff, _Model
from schema.runlog import RunLog

Key = Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]
SCHEMA_VERSION = 1


class PointGeometry(_Model):
    type: Literal["Point"] = "Point"
    coordinates: tuple[float, float] = Field(description="[longitude, latitude], WGS 84.")


MapPrice = Literal["free", "priced", "unknown"]


class ConnectorSummary(_Model):
    """One kind of connector at a location, so filters can ask for one connector that meets
    every condition at once. Connectors that would give the same entry appear once."""

    std: str = Field(description="Connector standard (OCPI 2.2.1 name).")
    kw: float | None = Field(default=None, ge=0, description="Maximum power, kW.")
    cur: Literal["ac", "dc"] | None = Field(
        default=None,
        description="'ac' or 'dc' from the feed's power_type (any AC_ value is 'ac'), for "
        "the map's AC and DC markers. Null when the feed gives no OCPI 2.2.1 value; "
        "never read from the connector standard.",
    )
    price: MapPrice = Field(description="'free' only when its price state is free_confirmed.")
    ppk: float | None = Field(
        default=None,
        ge=0,
        description="Pence per kWh including VAT: the highest energy price that can apply, "
        "with VAT added at the rate in the operator file's vat_not_stated where the feed "
        "gives none. Null when the tariff states no VAT and no such decision is recorded, "
        "or gives no energy price.",
    )
    out: bool = Field(
        description="True when the operator reported this connector's charge point as out of "
        "service (out_of_order, inoperative, planned or removed) in the fetch the file was "
        "built from. False for any other status, including unknown."
    )
    low: float | None = Field(
        default=None,
        ge=0,
        description="Pence per kWh: the lowest energy price, to the tenth of a penny (to "
        "the whole penny when it includes VAT, ADR 0003), that the tariffs the connector "
        "lists give (the operator's app or account as well as paying at the charger), for "
        "the label on the map (ADR 0026). Including VAT when "
        "lvat is true. Tariffs that charge nothing per kWh at all, tariffs named in "
        "zero_price_tariffs and tariffs outside their own dates are left out. Null when no "
        "price above 0p is left, or when a tariff left in is free, or free per kWh only at "
        "some times.",
    )
    lvat: bool | None = Field(
        default=None,
        description="Whether low includes VAT, including VAT added by the owner's "
        "vat_not_stated decision; null when low is null.",
    )
    lvar: bool | None = Field(
        default=None,
        description="Whether low applies only in some cases, such as at some times (the label "
        "then says 'from'); null when low is null.",
    )
    lt: str | None = Field(
        default=None,
        description="The label drawn above the location's point on the map for this "
        "connector, worded by pipeline/pricing.py: 'Free' only when its price state is "
        "free_confirmed, otherwise low as a price, such as '56p', 'from 39p' or "
        "'49.2p excl. VAT'. Null when there is neither.",
    )
    sch: str | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        pattern=r"^[0-9a-f]{10}$",
        description="Id of this connector's prices through the week in the layer's "
        "schedules, set only when its lowest price changes with nothing but the time of day "
        "or the day of the week (ADR 0026), so the map can show the price for now or a "
        "chosen time. Left out otherwise.",
    )
    plans: list[str] | None = Field(
        default=None,
        exclude_if=lambda value: not value,
        description="Ids of the plans in data/plans.json whose price is for some of a "
        "network's chargers only and that name a tariff this connector lists "
        "(charger_tariffs, ADR 0016): a visitor who ticked one sees its price here. Left "
        "out of the file when there are none.",
    )


class MapProperties(_Model):
    id: RecordId
    key: Key = Field(description="Detail file: data/loc/<first two characters>/<key>.json.")
    op: SourceId = Field(description="Operator registry id.")
    name: str | None = None
    kw: float | None = Field(default=None, ge=0, description="Highest connector power, kW.")
    plugs: list[str] = Field(description="Connector standards (OCPI 2.2.1 names), sorted.")
    evses: int = Field(ge=0)
    price: MapPrice = Field(
        description="'free' only when every connector's price state is free_confirmed; "
        "'priced' when any connector is priced; otherwise 'unknown'."
    )
    pt: str = Field(description="Price summary worded by pipeline/pricing.py.")
    cons: list[ConnectorSummary] = Field(description="Each kind of connector, sorted.")
    priv: str | None = Field(
        default=None,
        description="The words in the operator's name for the location that mark it private "
        "or restricted, as written (pipeline/access.py, ADR 0023); the map hides it unless "
        "the visitor asks. Null otherwise.",
    )
    taxi: bool = Field(
        default=False,
        description="True when every charge point is marked for taxis only, read so by the "
        "owner's decision in the operator file (nonstandard_parking_restrictions, ADR 0023); "
        "the map hides it unless the visitor asks.",
    )


class MapFeature(_Model):
    type: Literal["Feature"] = "Feature"
    geometry: PointGeometry
    properties: MapProperties


# One band of a connector's week: [start, low, lvat, lt, high]. start is the minute of the
# week in UK time (Monday 00:00 is 0) from which the band holds until the next one starts or
# the week ends; low, lvat and lt are as in ConnectorSummary for that time (null when no
# listed tariff gives a price per kWh then, and the connector's own label applies); high is
# the highest price per kWh including VAT its pay at the charger tariffs give then, as ppk
# (null when not known for that time, and ppk applies).
WeekBand = tuple[
    Annotated[int, Field(ge=0, lt=7 * 24 * 60)],
    Annotated[float, Field(ge=0)] | None,
    bool | None,
    str | None,
    Annotated[float, Field(ge=0)] | None,
]


class MapLayer(_Model):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    generated_at: AwareDatetime
    attribution: list[str] = Field(description="One attribution statement per operator.")
    licence_note: str
    features: list[MapFeature]
    schedules: dict[Annotated[str, Field(pattern=r"^[0-9a-f]{10}$")], list[WeekBand]] = Field(
        default_factory=dict,
        description="Connectors' prices through the week, by the id in their sch, each a "
        "list of bands [start, low, lvat, lt, high] in order of start, the first at 0 "
        "(owner's request, 28 November 2026; ADR 0026).",
    )


class ConnectorPriceOut(_Model):
    evse_uid: str
    connector_id: str
    state: PriceState
    text: str = Field(description="Worded by pipeline/pricing.py.")
    reason: str | None = None
    indicative: str | None = Field(default=None, description="For example '49.2p/kWh'.")
    tariff_ids: list[RecordId]
    unresolved_ids: list[RecordId]


class TariffOptionOut(_Model):
    """One tariff listed at a location, so people can compare them."""

    tariff_id: RecordId
    name: str | None = Field(
        default=None,
        description="The operator's own description, made readable when it looks like a "
        "system name or carries HTML tags (see pipeline/pricing.py readable_name).",
    )
    original_name: str | None = Field(
        default=None, description="The operator's text exactly, when name differs from it."
    )
    kind: str = Field(description="How it is paid for, from its OCPI type, in plain words.")
    state: MapPrice = Field(description="'free' only when its price state is free_confirmed.")
    text: str = Field(description="Worded by pipeline/pricing.py.")
    reason: str | None = None
    varies: str | None = Field(
        default=None, description="What the price depends on, such as the time of day."
    )
    connectors: int = Field(ge=0, description="How many of the location's connectors list it.")
    ppk_low: float | None = Field(
        default=None, ge=0, description="Lowest energy price that can apply, pence per kWh."
    )
    ppk_high: float | None = Field(
        default=None, ge=0, description="Highest energy price that can apply, pence per kWh."
    )
    includes_vat: bool | None = Field(
        default=None, description="Whether ppk_low and ppk_high include VAT."
    )
    published_by: str | None = Field(
        default=None,
        description="Set when the tariff was found in a related operator's feed, by the "
        "owner's decision in the operator file (tariffs_from, ADR 0020): that operator's "
        "name. Null when it is the location's own operator's tariff.",
    )


class TariffSource(_Model):
    """A related operator's feed that some of a location's tariffs were found in (ADR 0020)."""

    name: str = Field(description="The related operator's name.")
    note: str = Field(description="Why its tariffs are used here, shown with the location.")
    attribution: str
    source_url: str = Field(description="The related operator's tariff feed.")
    licence: str
    licence_url: str | None = None
    fetched_at: AwareDatetime


class SentCopyNote(_Model):
    """Set when an operator's data is a copy it sent, shown by the owner's decision in its
    operator file (sent_copy, ADR 0029), not a feed this project fetches."""

    received: dt.date = Field(description="When the copy came from the operator.")
    made_at: AwareDatetime = Field(description="When the operator made the copy.")
    channel: str = Field(description="How the copy came, for example 'email'.")
    note: str = Field(description="What the copy is and why it is shown, with the location.")
    files_url: str = Field(description="The repository page that lists the files as sent.")


class CoordinatesCorrection(_Model):
    published: Coordinates = Field(description="The coordinates exactly as the operator sent them.")
    note: str = Field(description="What was corrected and why, shown with the location.")


class LocationDetail(_Model):
    location: Location
    coordinates_corrected: CoordinatesCorrection | None = Field(
        default=None,
        description="Set when this project swapped the operator's latitude and longitude, "
        "by the owner's decision recorded in the operator file. Null otherwise.",
    )
    tariffs: list[Tariff] = Field(
        description="Every tariff this location's connectors list that was found."
    )
    prices: list[ConnectorPriceOut]
    tariff_options: list[TariffOptionOut] = Field(
        default_factory=list,
        description="Every tariff the connectors list, in the order first listed, "
        "including ones that could not be found.",
    )
    tariff_comparison: str | None = Field(
        default=None,
        description="Which listed tariff has the lowest energy price, worded by "
        "pipeline/pricing.py; null when they cannot be compared fairly.",
    )
    vat_note: str | None = Field(
        default=None,
        description="The footnote for prices here marked 'including VAT*', worded by "
        "pipeline/pricing.py: '* 20% VAT added by this project: the feed does not state "
        "VAT.' (vat_not_stated, ADR 0003). Null when no price here has VAT added.",
    )
    tariff_sources: list[TariffSource] = Field(
        default_factory=list,
        description="Related operators' feeds that some listed tariffs were found in, by the "
        "owner's decision in the operator file (tariffs_from, ADR 0020). Empty otherwise.",
    )
    attribution: str
    licence: str
    licence_url: str | None = None
    fetched_at: AwareDatetime
    sent_copy: SentCopyNote | None = Field(
        default=None,
        description="Set when the operator's data is a copy it sent (ADR 0029); fetched_at "
        "is then when the operator made the copy. Null for a fetched feed.",
    )


ProviderKindOut = Literal["roaming", "operator"]


class PlanOut(_Model):
    """One charging plan from a provider's own published page (providers/*.yaml)."""

    id: str = Field(description="<provider id>.<plan id>, unique across providers.")
    provider: str
    provider_kind: ProviderKindOut
    name: str
    pay_by: str
    fee_text: str = Field(description="Worded by pipeline/pricing.py.")
    price_text: str = Field(description="Worded by pipeline/pricing.py.")
    monthly_fee: float | None = Field(
        default=None, ge=0, description="Pounds a month including VAT; null when not published."
    )
    ppk: float | None = Field(
        default=None,
        ge=0,
        description="Fixed price in pence per kWh including VAT. Null for discounts, prices "
        "not published, prices that exclude VAT, and prices for some of a network's "
        "chargers only whose tariffs are not named in charger_tariffs.",
    )
    label: str | None = Field(
        default=None,
        description="ppk as the short label the map draws when the visitor ticked the plan "
        "and it is the lowest price at a location (ADR 0026), worded by pipeline/pricing.py, "
        "such as '39p', or 'from 44p' for a plan that applies only at some times. Null when "
        "ppk is null or would show as '0p'.",
    )
    only_at_some_times: bool = Field(
        default=False,
        description="True when the plan's price applies only at some times of day or on some "
        "days, as conditions says.",
    )
    charger_tariffs: list[str] = Field(
        default_factory=list,
        description="For a plan whose price is for some of a network's chargers only: the "
        "OCPI ids of the tariffs those chargers list in the feeds of operator_ids (ADR "
        "0016). Its price then counts only at connectors that list one of them (cons[].plans "
        "in the map file). Empty when the plan is for all of the networks' chargers, or when "
        "the feed does not tell its chargers apart, and then ppk is null.",
    )
    discount_percent: float | None = Field(default=None, gt=0, lt=100)
    networks: list[str]
    operator_ids: list[str] = Field(description="Operator registry ids the plan applies to.")
    conditions: str | None = None
    needs_testing: str | None = None
    fee_note: str | None = None
    attribution: str | None = None
    source_url: str
    checked: dt.date


class CheaperOut(_Model):
    """A way of paying an operator directly that its own pages show is cheaper than paying
    at the charger, worded without the price (providers/*.yaml cheaper_direct; ADR 0034)."""

    headline: str = Field(description="For example 'Cheaper in the evyve app'.")
    text: str = Field(
        description="The rest of the sentence and any condition, for example 'than paying "
        "by contactless. No subscription needed.'"
    )
    only_where_dc: bool = Field(
        description="Said only at locations with a DC charger: the operator's AC chargers "
        "are paid for in its app only."
    )
    source_url: str
    checked: dt.date


class WithheldOut(_Model):
    """An operator whose terms keep its own plans off the map (providers/*.yaml with
    own_networks and terms that forbid reuse or allow personal use only; ADR 0016)."""

    provider: str
    operator_ids: list[str] = Field(description="Operator registry ids of its own networks.")
    website: str
    terms_url: str | None = None
    cheaper: list[CheaperOut] = Field(
        default_factory=list,
        description="Ways of paying it directly that its own pages show are cheaper than "
        "paying at the charger, said without the price (ADR 0034).",
    )


class PlansFile(_Model):
    schema_version: Literal[1] = SCHEMA_VERSION
    generated_at: AwareDatetime
    note: str
    plans: list[PlanOut]
    withheld: list[WithheldOut] = Field(
        default_factory=list,
        description="Operators whose memberships or subscriptions may exist but are not "
        "shown, because their terms do not allow them to be republished.",
    )


class OperatorEntry(_Model):
    name: str
    fetched_at: AwareDatetime
    mode: Literal["fixtures", "live"]
    complete: bool
    mapped: int = Field(ge=0, description="Locations on the map.")
    not_mapped: int = Field(
        ge=0, description="Locations left off: coordinates not in the UK (pipeline/geography.py)."
    )
    not_mapped_ids: list[RecordId] = Field(description="Ids of the locations left off.")
    corrected: int = Field(
        default=0,
        ge=0,
        description="Locations shown after swapping latitude and longitude the operator sent "
        "the wrong way round.",
    )
    corrected_ids: list[RecordId] = Field(
        default_factory=list, description="Ids of the corrected locations."
    )
    tariffs: int = Field(ge=0)
    private: int = Field(
        default=0,
        ge=0,
        description="Locations hidden on the map unless the visitor asks: those whose name "
        "marks them private or restricted (pipeline/access.py), and those where every charge "
        "point is marked for taxis only (ADR 0023).",
    )
    priced_from_related: int = Field(
        default=0,
        ge=0,
        description="Connectors priced from a tariff found in a related operator's feed, by "
        "the owner's decision in the operator file (tariffs_from, ADR 0020).",
    )
    replaced: int = Field(
        default=0,
        ge=0,
        description="Locations left off because this feed sends them under another "
        "operator's country and party codes, and that operator's own feed is on the map, by "
        "the owner's decision in that operator's file (own_feed_over_copies, ADR 0027), or "
        "because they are older records of places that operator's own feed has on the map, "
        "named in pairs by the owner's decision (own_sites_over_old_records, ADR 0037).",
    )
    replaced_ids: list[RecordId] = Field(
        default_factory=list,
        description="Ids of the locations left off as copies or older records.",
    )
    replaced_by: dict[SourceId, int] = Field(
        default_factory=dict,
        description="How many were left off for each operator whose own feed is shown instead.",
    )
    attribution: str
    licence: str
    licence_url: str | None = None
    kept_from_previous: bool = Field(
        default=False,
        description="True when this run's fetch failed and the map shows the operator's last "
        "good copy, fetched at fetched_at (ADR 0018).",
    )
    sent_copy: SentCopyNote | None = Field(
        default=None,
        description="Set when the operator's data is a copy it sent (ADR 0029); fetched_at "
        "is then when the operator made the copy. Null for a fetched feed.",
    )


class FileEntry(_Model):
    path: str
    files: int = Field(ge=1)
    bytes: int = Field(ge=0)
    gzip_bytes: int = Field(ge=0, description="Size after gzip, as most browsers receive it.")


class Manifest(_Model):
    schema_version: Literal[1] = SCHEMA_VERSION
    generated_at: AwareDatetime
    operators: dict[SourceId, OperatorEntry]
    files: list[FileEntry]


class HistoryPoint(_Model):
    """One day's latest run for one operator."""

    date: dt.date
    fetched_at: AwareDatetime
    failed: bool
    complete: bool
    locations: int = Field(ge=0)
    connectors_with_tariff_pct: float | None = Field(default=None, ge=0, le=100)
    connectors_with_tariff_from_related_pct: float | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Connectors with a tariff found only in a related operator's feed, by the "
        "owner's decision in the operator file (tariffs_from, ADR 0020).",
    )
    evses_with_status_pct: float | None = Field(default=None, ge=0, le=100)


class OperatorStatus(_Model):
    name: str
    last_attempt: AwareDatetime | None = None
    last_success: AwareDatetime | None = None
    latest: RunLog | None = Field(default=None, description="The most recent run log.")
    history: list[HistoryPoint] = Field(description="Up to 30 days, oldest first.")
    sent_copy: SentCopyNote | None = Field(
        default=None,
        description="Set when the operator's data is a copy it sent (ADR 0029), so its runs "
        "read that copy and fetch nothing. Null for a fetched feed.",
    )


class StatusFile(_Model):
    schema_version: Literal[1] = SCHEMA_VERSION
    generated_at: AwareDatetime
    operators: dict[SourceId, OperatorStatus]

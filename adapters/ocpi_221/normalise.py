"""Convert OCPI 2.2.1 Location and Tariff objects into the project's own models.

Field meanings follow OCPI 2.2.1 sections 8 (Locations) and 11 (Tariffs). A value that
is not valid OCPI is recorded as "unknown" and logged as an issue, never guessed. The one
exceptions are an EVSE status the operator file maps in nonstandard_statuses, the owner's
recorded decision, which may read such a value only as working or out_of_order, and a
parking restriction it maps in nonstandard_parking_restrictions, which may read such a
value only as taxis_only. Parking restrictions sent as one comma-separated string rather
than a list are read as that list (_parking_restrictions). Power worked out from an AC
voltage the operator file names in line_to_line_voltage uses the voltage it is read as,
and the connector says so (_max_kw). An AC connector whose feed gives no number of phases
is read with the phases the operator file names in assumed_ac_phases, saying so.
"""

from collections import Counter
from datetime import UTC, datetime

from schema.models import (
    EVSE,
    Address,
    Connector,
    Coordinates,
    Location,
    OpeningHours,
    Operator,
    PriceComponent,
    Provenance,
    RegularHours,
    Tariff,
    TariffElement,
    TariffRestrictions,
)
from schema.operator import OperatorConfig
from schema.overlaps import decided_by_width, overlapping

EVSE_STATUSES = {
    "AVAILABLE": "available",
    "BLOCKED": "blocked",
    "CHARGING": "charging",
    "INOPERATIVE": "inoperative",
    "OUTOFORDER": "out_of_order",
    "PLANNED": "planned",
    "REMOVED": "removed",
    "RESERVED": "reserved",
    "UNKNOWN": "unknown",
}
POWER_TYPES = {
    "AC_1_PHASE": "ac_1_phase",
    "AC_2_PHASE": "ac_2_phase",
    "AC_2_PHASE_SPLIT": "ac_2_phase_split",
    "AC_3_PHASE": "ac_3_phase",
    "DC": "dc",
}
# Phases to multiply voltage and amperage by. OCPI gives max_voltage line to neutral for
# AC_3_PHASE. It does not say how to read voltage for two-phase supplies, so those are
# only given a power figure when the feed states max_electric_power.
PHASES = {"ac_1_phase": 1, "ac_3_phase": 3, "dc": 1}
FORMATS = {"SOCKET": "socket", "CABLE": "cable"}
PARKING_RESTRICTIONS = {
    "EV_ONLY": "ev_only",
    "PLUGGED": "plugged",
    "DISABLED": "disabled",
    "CUSTOMERS": "customers",
    "MOTORCYCLES": "motorcycles",
}
CAPABILITIES = {
    value: value.lower()
    for value in (
        "CHARGING_PROFILE_CAPABLE",
        "CHARGING_PREFERENCES_CAPABLE",
        "CHIP_CARD_SUPPORT",
        "CONTACTLESS_CARD_SUPPORT",
        "CREDIT_CARD_PAYABLE",
        "DEBIT_CARD_PAYABLE",
        "PED_TERMINAL",
        "REMOTE_START_STOP_CAPABLE",
        "RESERVABLE",
        "RFID_READER",
        "START_SESSION_CONNECTOR_REQUIRED",
        "TOKEN_GROUP_CAPABLE",
        "UNLOCK_CAPABLE",
    )
}
PARKING_TYPES = {
    value: value.lower()
    for value in (
        "ALONG_MOTORWAY",
        "PARKING_GARAGE",
        "PARKING_LOT",
        "ON_DRIVEWAY",
        "ON_STREET",
        "UNDERGROUND_GARAGE",
    )
}
DIMENSIONS = {"ENERGY": "energy", "FLAT": "flat", "PARKING_TIME": "parking_time", "TIME": "time"}
TARIFF_TYPES = {
    "AD_HOC_PAYMENT": "ad_hoc_payment",
    "PROFILE_CHEAP": "profile_cheap",
    "PROFILE_FAST": "profile_fast",
    "PROFILE_GREEN": "profile_green",
    "REGULAR": "regular",
}
RESERVATIONS = {"RESERVATION": "reservation", "RESERVATION_EXPIRES": "reservation_expires"}
RESTRICTION_FIELDS = (
    "start_time",
    "end_time",
    "start_date",
    "end_date",
    "min_kwh",
    "max_kwh",
    "min_current",
    "max_current",
    "min_power",
    "max_power",
    "min_duration",
    "max_duration",
)


class IssueLog:
    """Counts data problems, so a feed with thousands of records gives a short report."""

    def __init__(self) -> None:
        self._counts: Counter[str] = Counter()

    def add(self, message: str) -> None:
        self._counts[message] += 1

    def lines(self) -> list[str]:
        return [m if n == 1 else f"{m} ({n} times)" for m, n in sorted(self._counts.items())]


def publish_allowed(raw: dict, config: OperatorConfig, issues: IssueLog) -> bool:
    """Whether a location may be kept, going by its OCPI 2.2.1 publish flag.

    OCPI 2.2.1 says a location with publish set to false may not be shown on a website or
    app, so those are never kept. A location with no flag is skipped too, unless the
    operator file records the owner's decision to show such locations
    (missing_publish_flag). Any other value is skipped.
    """
    publish = raw.get("publish")
    if publish is True:
        return True
    if publish is False:
        issues.add("location not kept: publish is false")
        return False
    if publish is None:
        if config.missing_publish_flag is not None:
            issues.add(
                "location has no publish flag; kept under the decision recorded in the "
                "operator file"
            )
            return True
        issues.add("location not kept: publish flag missing")
        return False
    issues.add(f"location not kept: publish flag {publish!r} is not true or false")
    return False


def excluded_by_owner(raw: dict, config: OperatorConfig, issues: IssueLog) -> bool:
    """Whether the operator file records the owner's decision to leave this whole location
    off the map (excluded_locations), matched by its exact OCPI id. A listed location that
    names evse_uids stays, and only those EVSEs are left off (excluded_evses)."""
    decision = config.excluded_locations
    if decision is None or raw.get("id") is None:
        return False
    if str(raw["id"]) in {item.id for item in decision.locations if not item.evse_uids}:
        issues.add(
            f"location {str(raw['id'])!r} not kept: left off under the decision recorded in "
            "the operator file"
        )
        return True
    return False


def excluded_evses(raw: dict, config: OperatorConfig) -> set[str]:
    """The uids of this location's EVSEs that the operator file's excluded_locations
    decision leaves off the map, matched by the location's exact OCPI id."""
    decision = config.excluded_locations
    if decision is None or raw.get("id") is None:
        return set()
    return {
        uid for item in decision.locations if item.id == str(raw["id"]) for uid in item.evse_uids
    }


def parse_ocpi_datetime(value: object) -> datetime | None:
    """OCPI timestamps are UTC; one without a time zone designator means UTC."""
    if value in (None, ""):
        return None
    parsed = datetime.fromisoformat(str(value))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _last_updated(raw: dict, what: str, issues: IssueLog) -> datetime | None:
    """A record's last_updated, or None if it is not a real date and time.

    Some feeds send placeholders such as "0000-00-00T00:00:00Z". The record is kept and
    the date recorded as unknown, so an EVSE whose own date is unknown too has its status
    recorded as unknown (_evse). Tariff start and end dates stay strict, because a wrong
    one could show a price that is not in force.
    """
    try:
        return parse_ocpi_datetime(raw.get("last_updated"))
    except (TypeError, ValueError):
        issues.add(
            f"{what} last_updated {raw.get('last_updated')!r} is not a valid date and time; "
            "recorded as unknown"
        )
        return None


def _party(raw: dict, config: OperatorConfig) -> tuple[str, str]:
    return (
        raw.get("country_code") or config.ocpi_country_code,
        raw.get("party_id") or config.ocpi_party_id,
    )


def location_record_id(raw: dict, config: OperatorConfig) -> str | None:
    """The id location_from_ocpi gives this record, or None if it has no OCPI id."""
    if raw.get("id") in (None, ""):
        return None
    country, party = _party(raw, config)
    return f"{config.id}:{country}:{party}:{raw['id']}"


def _provenance(config: OperatorConfig, source_url: str, fetched_at: datetime) -> Provenance:
    return Provenance(
        source_id=config.id,
        source_url=source_url,
        licence=config.licence.name if config.licence else "unknown",
        fetched_at=fetched_at,
        last_confirmed_at=fetched_at,
        method="operator_feed",
        confidence="high",
    )


def _max_kw(
    raw: dict, power_type: str, issues: IssueLog, config: OperatorConfig | None = None
) -> tuple[float | None, str | None]:
    """The connector's power in kW, and a note when it was worked out from a voltage other
    than the one published (the owner's line_to_line_voltage decision)."""
    watts = raw.get("max_electric_power")
    if watts:
        return round(watts / 1000, 2), None
    phases = PHASES.get(power_type)
    volts, amps = raw.get("max_voltage"), raw.get("max_amperage")
    decision = config.line_to_line_voltage if config else None
    note = None
    if (
        decision is not None
        and power_type in ("ac_1_phase", "ac_3_phase")
        and volts == decision.published_volts
        and amps
    ):
        issues.add(
            f"connector max_voltage {volts} V on {power_type}; power worked out at "
            f"{decision.read_as_volts} V under the decision recorded in the operator file"
        )
        note = (
            f"Worked out by this project at {decision.read_as_volts} V: the feed gives "
            f"{volts} V, which UK supplies do not give between one phase and neutral."
        )
        volts = decision.read_as_volts
    if phases and volts and amps:
        return round(volts * amps * phases / 1000, 2), note
    issues.add(f"connector power not calculated for power_type {power_type!r}")
    return None, None


def _ocpi_id(value: object, what: str, issues: IssueLog) -> object:
    """An OCPI id sent as a JSON number, read as its digits; anything else unchanged.

    OCPI 2.2.1 ids are strings. A whole number names the same record either way, so it is
    read as the string of its digits and logged as an issue rather than dropping the record.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        issues.add(f"{what} id is a number, not a string; read as its digits")
        return str(value)
    return value


def _connector(
    raw: dict, tariff_prefix: str, issues: IssueLog, config: OperatorConfig
) -> Connector:
    standard = raw.get("standard")
    socket_types = config.socket_types.types if config.socket_types else {}
    if standard is None and raw.get("socket_type") in socket_types:
        standard = socket_types[raw["socket_type"]]
        issues.add(
            f"connector has no standard; socket_type {raw['socket_type']!r} read as "
            f"{standard} under the decision recorded in the operator file"
        )
    elif not isinstance(standard, str) or not standard.replace("_", "").isalnum():
        issues.add(f"connector standard {standard!r} is not valid; recorded as unknown")
        standard = "unknown"
    power_type = POWER_TYPES.get(raw.get("power_type"), "unknown")
    assumed = config.assumed_ac_phases
    phases_assumed = (
        power_type == "unknown"
        and assumed is not None
        and raw.get("power_type") in assumed.published_power_types
    )
    if phases_assumed:
        power_type = assumed.power_type
        issues.add(
            f"connector power_type {raw['power_type']!r} gives no number of phases; shown as "
            f"{power_type} under the decision recorded in the operator file"
        )
    if power_type == "unknown":
        issues.add(f"connector power_type {raw.get('power_type')!r} is not an OCPI 2.2.1 value")
    max_kw, max_kw_note = _max_kw(raw, power_type, issues, config)
    if phases_assumed and max_kw is not None and not raw.get("max_electric_power"):
        phases = "single phase" if power_type == "ac_1_phase" else "three phase"
        max_kw_note = (
            f"Worked out by this project as {phases}: the feed says AC but gives no number "
            "of phases or power."
        )
    return Connector(
        id=_ocpi_id(raw["id"], "connector", issues),
        standard=standard,
        format=FORMATS.get(raw.get("format"), "unknown"),
        power_type=power_type,
        max_kw=max_kw,
        max_kw_note=max_kw_note,
        tariff_ids=[f"{tariff_prefix}:{tariff_id}" for tariff_id in raw.get("tariff_ids") or []],
    )


def evse_status(
    raw: dict,
    fallback_time: datetime | None,
    issues: IssueLog,
    config: OperatorConfig,
) -> tuple[str, datetime | None]:
    """An EVSE's status and when the operator last reported it, read by the project's
    rules. Used for a whole EVSE (_evse) and for a status refresh, which reads only these
    two fields (adapters.statuses), so both always read a status the same way."""
    status = EVSE_STATUSES.get(raw.get("status"))
    decision = config.nonstandard_statuses
    if status is None and decision is not None and raw.get("status") in decision.statuses:
        status = decision.statuses[raw["status"]]
        issues.add(
            f"EVSE status {raw['status']!r} is not an OCPI 2.2.1 value; shown as {status} "
            "under the decision recorded in the operator file"
        )
    elif status is None and config.status_from_connectors is not None:
        status = _status_from_connectors(raw, issues)
    elif status is None:
        issues.add(
            f"EVSE status {raw.get('status')!r} is not an OCPI 2.2.1 value; recorded as unknown"
        )
        status = "unknown"
    status_at = _last_updated(raw, "EVSE", issues) or fallback_time
    if status != "unknown" and status_at is None:
        issues.add("EVSE status has no timestamp; recorded as unknown")
        status = "unknown"
    return status, status_at


def _evse(
    raw: dict,
    fallback_time: datetime | None,
    prefix: str,
    issues: IssueLog,
    config: OperatorConfig,
) -> EVSE:
    status, status_at = evse_status(raw, fallback_time, issues, config)
    return EVSE(
        uid=raw["uid"],
        evse_id=raw.get("evse_id"),
        physical_reference=_physical_reference(raw.get("physical_reference")),
        status=status,
        status_at=status_at,
        parking_restrictions=_parking_restrictions(raw.get("parking_restrictions"), issues, config),
        directions=_directions(raw.get("directions"), "EVSE", issues),
        floor_level=_floor_level(raw.get("floor_level"), issues, config),
        capabilities=_capabilities(raw.get("capabilities"), issues),
        connectors=[_connector(c, prefix, issues, config) for c in raw.get("connectors") or []],
    )


def _status_from_connectors(raw: dict, issues: IssueLog) -> str:
    """An EVSE's status from its connectors' status, a field outside OCPI 2.2.1, when every
    connector gives the same OCPI 2.2.1 status in any case; otherwise unknown. Used only
    under the owner's decision in status_from_connectors (ADR 0030)."""
    sent = {
        c.get("status").upper() if isinstance(c.get("status"), str) else c.get("status")
        for c in raw.get("connectors") or []
        if isinstance(c, dict)
    }
    what = f"EVSE status {raw.get('status')!r} is not an OCPI 2.2.1 value"
    if len(sent) == 1 and (only := next(iter(sent))) in EVSE_STATUSES:
        issues.add(
            f"{what}; read as its connectors' status {only} under the decision recorded "
            "in the operator file"
        )
        return EVSE_STATUSES[only]
    reason = "its connectors differ" if len(sent) > 1 else "its connectors give no OCPI status"
    issues.add(f"{what} and {reason}; recorded as unknown")
    return "unknown"


def _left_off(evse: object, location: dict, uids: set[str], issues: IssueLog) -> bool:
    """Whether the owner's decision leaves this EVSE off, logging it if so."""
    if not uids or not isinstance(evse, dict) or evse.get("uid") not in uids:
        return False
    issues.add(
        f"EVSE {evse['uid']!r} at location {str(location['id'])!r} not kept: left off under "
        "the decision recorded in the operator file"
    )
    return True


def _physical_reference(value: object) -> str | None:
    """The label on the charge point as text, or None when none is given."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _parking_restrictions(values: object, issues: IssueLog, config: OperatorConfig) -> list[str]:
    """OCPI 2.2.1 parking restrictions, in the order sent, each once. Other values are
    ignored and logged, unless the operator file maps them in
    nonstandard_parking_restrictions, the owner's recorded decision.

    OCPI 2.2.1 parking_restrictions is a list. Some feeds send one string of the same
    values in lower case, separated by commas, such as "ev_only,plugged"; it is read as the
    list of those values in upper case and logged, and each value is then checked as usual.
    """
    if values in (None, [], ""):
        return []
    if isinstance(values, str):
        issues.add("EVSE parking_restrictions is one string, not a list; read as a list")
        values = [part.strip().upper() for part in values.split(",") if part.strip()]
    if not isinstance(values, list):
        issues.add("EVSE parking_restrictions is not a list; ignored")
        return []
    decision = config.nonstandard_parking_restrictions
    kept = []
    for value in values:
        restriction = PARKING_RESTRICTIONS.get(value) if isinstance(value, str) else None
        if restriction is None and decision is not None and value in decision.restrictions:
            restriction = decision.restrictions[value]
            issues.add(
                f"EVSE parking restriction {value!r} is not an OCPI 2.2.1 value; read as "
                f"{restriction} under the decision recorded in the operator file"
            )
        if restriction is None:
            issues.add(f"EVSE parking restriction {value!r} is not an OCPI 2.2.1 value; ignored")
        elif restriction not in kept:
            kept.append(restriction)
    return kept


def _floor_level(value: object, issues: IssueLog, config: OperatorConfig) -> str | None:
    """The level the charge point is on, as published, with spaces at either end removed,
    or None when none is given. Not read where the operator file records the owner's
    decision in floor_level_not_read (ADR 0030)."""
    if value is None:
        return None
    if not isinstance(value, str):
        issues.add("EVSE floor_level is not a string; ignored")
        return None
    if not value.strip():
        return None
    if config.floor_level_not_read is not None:
        issues.add("EVSE floor_level not read, under the decision recorded in the operator file")
        return None
    return value.strip()


def _capabilities(values: object, issues: IssueLog) -> list[str]:
    """OCPI 2.2.1 capabilities, in the order sent, each once. Other values are ignored and
    logged."""
    if values in (None, []):
        return []
    if not isinstance(values, list):
        issues.add("EVSE capabilities is not a list; ignored")
        return []
    kept = []
    for value in values:
        capability = CAPABILITIES.get(value) if isinstance(value, str) else None
        if capability is None:
            issues.add(f"EVSE capability {value!r} is not an OCPI 2.2.1 value; ignored")
        elif capability not in kept:
            kept.append(capability)
    return kept


def _parking_type(value: object, issues: IssueLog) -> str | None:
    """OCPI 2.2.1 parking_type in lower case; None when not given. Any other value is
    recorded as unknown (None) and logged."""
    if value is None:
        return None
    parking_type = PARKING_TYPES.get(value) if isinstance(value, str) else None
    if parking_type is None:
        issues.add(
            f"location parking_type {value!r} is not an OCPI 2.2.1 value; recorded as unknown"
        )
    return parking_type


def _directions(value: object, what: str, issues: IssueLog) -> str | None:
    """OCPI 2.2.1 directions, a list of DisplayText, as the operator's text: the English
    entry where there is one, with spaces at either end removed. None when there is no
    text. The text is kept as published; the map shows it as text only (ADR 0030).

    One DisplayText object sent on its own, as Monta sends every note, is read as a list of
    one and logged, by the owner's decision of 6 November 2026 (ADR 0030)."""
    if value in (None, []):
        return None
    if isinstance(value, dict):
        issues.add(
            f"{what} directions is one DisplayText object, not a list; read as a list of one"
        )
        value = [value]
    if not isinstance(value, list) or not all(isinstance(entry, dict) for entry in value):
        issues.add(f"{what} directions is not a list of DisplayText; ignored")
        return None
    text = _english_text(value)
    return text.strip() if isinstance(text, str) and text.strip() else None


def _opening_hours(raw: dict | None, issues: IssueLog) -> OpeningHours | None:
    if not raw:
        return None
    if raw.get("twentyfourseven"):
        return OpeningHours(twenty_four_seven=True)
    regular = [
        RegularHours(
            weekday=hours["weekday"],
            period_begin=hours["period_begin"],
            period_end=hours["period_end"],
        )
        for hours in raw.get("regular_hours") or []
    ]
    if not regular:
        issues.add("opening_times gives no hours; recorded as unknown")
        return None
    return OpeningHours(twenty_four_seven=False, regular_hours=regular)


def _country(value: object, issues: IssueLog) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and len(value) == 3 and value.isalpha() and value.isupper():
        return value
    issues.add(f"location country {value!r} is not ISO 3166-1 alpha-3; recorded as unknown")
    return None


def location_from_ocpi(
    raw: dict,
    config: OperatorConfig,
    *,
    source_url: str,
    fetched_at: datetime,
    issues: IssueLog,
) -> Location:
    """Convert one OCPI Location. Raises KeyError, TypeError or ValueError if unusable."""
    country, party = _party(raw, config)
    prefix = f"{config.id}:{country}:{party}"
    last_updated = _last_updated(raw, "location", issues)
    coordinates = raw["coordinates"]
    left_off = excluded_evses(raw, config)
    return Location(
        id=f"{prefix}:{_ocpi_id(raw['id'], 'location', issues)}",
        name=raw.get("name"),
        address=Address(
            street=raw.get("address"),
            city=raw.get("city"),
            postal_code=raw.get("postal_code"),
            country=_country(raw.get("country"), issues),
        ),
        coordinates=Coordinates(
            latitude=float(coordinates["latitude"]), longitude=float(coordinates["longitude"])
        ),
        time_zone=raw.get("time_zone"),
        operator=Operator(
            registry_id=config.id,
            name=(raw.get("operator") or {}).get("name") or config.display_name,
        ),
        opening_hours=_opening_hours(raw.get("opening_times"), issues),
        directions=_directions(raw.get("directions"), "location", issues),
        parking_type=_parking_type(raw.get("parking_type"), issues),
        evses=[
            _evse(e, last_updated, prefix, issues, config)
            for e in raw.get("evses") or []
            if not _left_off(e, raw, left_off, issues)
        ],
        last_updated=last_updated,
        provenance=_provenance(config, source_url, fetched_at),
    )


# Congestion fee extensions, read only under the owner's congestion_fees decision.
CONGESTION_RESTRICTIONS = ("min_vehicle_soc", "min_congestion_threshold")
CONGESTION_TIME = "CONGESTION_TIME"


def _restrictions(
    raw: dict | None,
    issues: IssueLog,
    config: OperatorConfig | None = None,
    kinds: str = "",
) -> TariffRestrictions | None:
    if not raw:
        return None
    congestion = config is not None and config.congestion_fees is not None
    extensions = {}
    for name in raw:
        if congestion and name in CONGESTION_RESTRICTIONS:
            if raw[name] is not None:
                extensions[name] = raw[name]
                issues.add(
                    f"tariff restriction {name!r} is not an OCPI 2.2.1 field; read under the "
                    "congestion_fees decision recorded in the operator file"
                )
        elif name not in (*RESTRICTION_FIELDS, "day_of_week", "reservation"):
            # Saying which kinds of price it was on shows whether ignoring it could change a
            # price shown (an energy price) or only an extra.
            on = f" (on {kinds} prices)" if kinds else ""
            issues.add(f"tariff restriction {name!r} is not an OCPI 2.2.1 field; ignored{on}")
    reservation = raw.get("reservation")
    if reservation is not None and reservation not in RESERVATIONS:
        raise ValueError(f"unknown reservation restriction {reservation!r}")
    return TariffRestrictions(
        **{name: raw[name] for name in RESTRICTION_FIELDS if raw.get(name) is not None},
        day_of_week=[day.lower() for day in raw.get("day_of_week") or []],
        reservation=RESERVATIONS.get(reservation) if reservation else None,
        **extensions,
    )


def _dimension(value: str, config: OperatorConfig, issues: IssueLog) -> str:
    """A price component type. Raises KeyError for one that is not OCPI 2.2.1, so the
    tariff is skipped, except CONGESTION_TIME under the owner's congestion_fees decision."""
    if value == CONGESTION_TIME and config.congestion_fees is not None:
        issues.add(
            "price component CONGESTION_TIME is not an OCPI 2.2.1 type; read as a congestion "
            "fee under the congestion_fees decision recorded in the operator file"
        )
        return "congestion_time"
    return DIMENSIONS[value]


def _english_text(entries: list[dict] | None) -> str | None:
    if not entries:
        return None
    for entry in entries:
        if str(entry.get("language", "")).lower().startswith("en"):
            return entry.get("text")
    return entries[0].get("text")


def _untimed(elements: list[TariffElement], config: OperatorConfig, issues: IssueLog) -> bool:
    """Whether the tariff is read under the owner's untimed_price_elements decision (ADR
    0036): two or more elements, none with conditions, that give different prices."""
    if config.untimed_price_elements is None or len(elements) < 2:
        return False
    if any(element.restrictions for element in elements):
        return False
    prices = {
        tuple((c.type, c.price, c.vat, c.step_size) for c in e.price_components) for e in elements
    }
    if len(prices) < 2:
        return False
    issues.add(
        "tariff elements give different prices with no conditions; every one shown as a "
        "price that may apply under the decision recorded in the operator file"
    )
    return True


def _narrower_first(
    elements: list[TariffElement], config: OperatorConfig, issues: IssueLog
) -> bool:
    """Whether the tariff is read under the owner's narrower_elements_first decision (ADR
    0043): elements for charging that can apply at the same time, where the one that applies
    in fewer cases always settles the price."""
    if config.narrower_elements_first is None:
        return False
    charging = [e for e in elements if not (e.restrictions and e.restrictions.reservation)]
    if not overlapping(charging) or not any(e.restrictions for e in charging):
        return False
    if not decided_by_width(charging):
        issues.add(
            "tariff elements overlap at different prices with neither inside the other; read "
            "in the order sent, as OCPI 2.2.1 says"
        )
        return False
    issues.add(
        "tariff elements overlap; the one that applies in fewer cases is used first under the "
        "decision recorded in the operator file"
    )
    return True


def tariff_from_ocpi(
    raw: dict,
    config: OperatorConfig,
    *,
    source_url: str,
    fetched_at: datetime,
    issues: IssueLog,
) -> Tariff:
    """Convert one OCPI Tariff. Raises KeyError, TypeError or ValueError if unusable."""
    country, party = _party(raw, config)
    tariff_type = raw.get("type")
    if tariff_type is not None and tariff_type not in TARIFF_TYPES:
        issues.add(f"tariff type {tariff_type!r} is not an OCPI 2.2.1 value; ignored")
    raw_elements = raw.get("elements") or []
    if isinstance(raw_elements, dict):
        # OCPI 2.2.1 elements is a list. One element sent on its own is read as a list of
        # one; its price components and restrictions are read exactly as sent.
        issues.add("tariff elements is one object, not a list; read as a list of one")
        raw_elements = [raw_elements]
    elements = [
        TariffElement(
            price_components=[
                PriceComponent(
                    type=_dimension(component["type"], config, issues),
                    price=component["price"],
                    vat=component.get("vat"),
                    step_size=component.get("step_size"),
                )
                for component in element["price_components"]
            ],
            restrictions=_restrictions(
                element.get("restrictions"),
                issues,
                config,
                " and ".join(sorted({str(c.get("type")) for c in element["price_components"]})),
            ),
        )
        for element in raw_elements
    ]
    untimed = _untimed(elements, config, issues)
    return Tariff(
        id=f"{config.id}:{country}:{party}:{raw['id']}",
        currency=raw["currency"],
        type=TARIFF_TYPES.get(tariff_type) if tariff_type else None,
        elements=elements,
        untimed_elements=untimed,
        narrower_first=not untimed and _narrower_first(elements, config, issues),
        min_price=(raw.get("min_price") or {}).get("excl_vat"),
        max_price=(raw.get("max_price") or {}).get("excl_vat"),
        alt_text=_english_text(raw.get("tariff_alt_text")),
        alt_url=raw.get("tariff_alt_url"),
        start_date_time=parse_ocpi_datetime(raw.get("start_date_time")),
        end_date_time=parse_ocpi_datetime(raw.get("end_date_time")),
        last_updated=_last_updated(raw, "tariff", issues),
        provenance=_provenance(config, source_url, fetched_at),
    )

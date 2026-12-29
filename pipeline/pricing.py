"""How prices are shown to people using the map.

The site is for a UK audience, so prices are only ever shown in pounds and pence. The
regulations describe the price in reference data as "the price in pence per kilowatt hour"
(Public Charge Point Regulations 2023, regulation 10(6)(d)(iv)).

- A tariff published in any currency other than GBP is shown as "Price unknown", with the
  reason. Prices are never converted: a converted figure is not what the operator charges.
- "Free" is shown only for a GBP tariff whose price_state is free_confirmed, and never for
  one the owner has named in zero_price_tariffs in the operator file (ADR 0022), which
  shows "Price unknown" while its prices are all zero.
- Energy prices are shown in pence per kWh, as the blueprint asks. VAT is added only when
  every component that costs something states it. Otherwise prices are shown as
  published (OCPI prices exclude VAT) and marked "excluding VAT, VAT not stated".
- Where the owner has recorded vat_not_stated in the operator file (ADR 0003, amended 22
  October 2026), its rate is added to each component that gives no VAT figure
  (`added_vat`), and the price says this project added it: "including VAT*", the
  asterisk pointing to one footnote with the prices, "* 20% VAT added by this project:
  the feed does not state VAT." (vat_footnote; owner, 28 November 2026, ADR 0003).
- Where the owner has recorded vat_in_price in the operator file (ADR 0003, amended 23
  October 2026), `added_vat` is VAT_IN_PRICE: a component's stated VAT is read as already
  in its price, so nothing is added, and the price says it was read that way.
- Where the owner has recorded vat_unstated_in_price (ADR 0003, amended 2 December 2026),
  `added_vat` is VAT_UNSTATED_IN_PRICE: a component that gives no VAT figure is read as
  already including VAT, says so in the same words, and keeps the figure as published,
  to the tenth of a penny, because it is the price the operator shows drivers (Qwello's
  32.5p per kWh). A component that gives its own VAT figure has it added.
- A start date that had passed when the tariff was read is left out of its conditions
  (owner, 15 November 2026): from then on the element applies as if it had no start date,
  so "from 23 October 2025" is not shown with a price fetched in November 2026, and the
  price is not taken to apply only in some cases. Dates are read in UK time.
- A time of day from midnight to 23:59, like midnight to midnight, is read as all day
  (owner, 16 November 2026, ADR 0003): it is not shown, and the price is not taken to
  apply only at some times.
- Elements that give exactly the same prices, split only by time of day, every day, and
  that together cover every minute of the day, are read as one price with no time (owner,
  21 November 2026, ADR 0003): Go Zero's "66p per kWh from 22:00 to 06:00, 66p per kWh
  from 06:00 to 22:00" is "66p per kWh", and its label is not marked "from".
- A tariff marked untimed_elements, under the owner's untimed_price_elements decision of
  1 December 2026 (ADR 0036), has two or more elements with no conditions that give
  different prices: the feed cannot say when each applies, so every one is shown as a
  price that may apply, such as "59p to 69p per kWh", and the tariff's price "depends on
  conditions the feed does not give". Its label is marked "from", and it has no prices by
  time of the week.
- A tariff marked narrower_first, under the owner's narrower_elements_first decision (ADR
  0043), has elements that can apply at the same time: the one that applies in fewer cases
  is used, whatever order the feed lists them in, so 67p from 16:00 to 19:59 is used
  before 56p from 07:00 to 23:59. Prices that change nothing are left out, and
  a charge that stops says so ("after 45 minutes until 345 minutes"). A minute that no
  element covers between two times (06:59 to 07:00) is left out of its opening-hours lines,
  as is, for any tariff, a single minute whose price is on another line.
- Sums are done in exact decimal arithmetic, so half pennies round up as expected.
- A price that includes VAT is shown to the whole penny, half pennies rounding up, by the
  owner's decision of 14 November 2026 (ADR 0003): drivers are charged whole pence, and a
  feed that gives its prices excluding VAT, rounded to whole pence, gives a tenth of a
  penny once VAT is added (Pod's 0.37 with VAT 20 is 44.4p, where its app shows 44p).
  The figure can be a penny out where two whole-pence prices fit the feed's figure. A
  price whose VAT is not stated is shown as published, to the tenth of a penny.
- Reservation fees are not shown as charging prices.
- A congestion fee (CONGESTION_TIME, an extension of OCPI 2.2.1) is read only where the
  operator file records the owner's congestion_fees decision (1 December 2026). It is
  shown per minute after the other charges, with its conditions ("when the battery is at
  80% or more and the site is at least 50% busy"), and never in the price per kWh, the
  cheapest comparison or the map label.
- An element with no conditions after elements that give its kinds of charge at every
  time of the week is never reached, so it is left out (owner, 1 December 2026, ADR 0003).
- Energy prices that depend only on time of day and day of the week, cover the whole week
  and differ are laid out like opening hours, one line per time, with other charges on
  "Plus" lines and the VAT note last (owner, 1 December 2026, ADR 0003).
- Prices that apply only at some times or after some time are shown with their
  conditions, read as OCPI 2.2.1 section 11 describes them: for each kind of charge, the
  first tariff element whose restrictions match applies, and an element with no
  restrictions after the others is the price "otherwise".
- A price said again under conditions that change nothing, or once for each day of the
  week, is said once (ADR 0003, 29 December 2026).
- When a site lists several tariffs, each is shown with how it is paid for (its OCPI
  type), what its price depends on, and, when energy prices can be compared on the same
  VAT basis, which listed tariff has the lowest energy price. Other charges are never
  folded into that comparison, so it says so.
- The label above a point on the map (ADR 0026) is the lowest price per kWh a connector's
  tariffs give, marked "from" when it applies only in some cases and "excl. VAT" when VAT
  is not stated (and not added by the owner's decision), or "Free" when the connector is
  confirmed free. A price that would show as "0p" is never a label.
"""

import html
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Protocol
from zoneinfo import ZoneInfo

from schema.models import PriceComponent, Tariff, TariffElement, TariffRestrictions
from schema.overlaps import ALL_DAY, days_joined, narrower_first, without_repeats

DISPLAY_CURRENCY = "GBP"
NON_ENERGY_UNITS = (
    ("flat", "per session"),
    ("time", "per hour charging"),
    ("parking_time", "per hour parked"),
)
# A congestion fee (not OCPI 2.2.1, read only under the owner's congestion_fees decision of
# 1 December 2026) is charged per hour in the feed and shown per minute, after the price per
# kWh and never in it or in the map label.
CONGESTION_UNIT = "per minute congestion fee"


def per_minute(amount: Decimal) -> str:
    """A price per hour as a price per minute: 30.00 becomes "50p", 90.00 "£1.50"."""
    value = _decimal(amount) / 60
    return pence(value) if value < 1 else pounds(value)


# OCPI 2.2.1 section 11.4.7 (TariffType), in plain words.
TARIFF_KINDS = {
    "ad_hoc_payment": "Pay at the charger, for example by card",
    "regular": "With an account, app or card from a charging provider",
    "profile_cheap": "When the session is set to the cheapest charging",
    "profile_fast": "When the session is set to the fastest charging",
    "profile_green": "When the session is set to the greenest charging",
}
UNSTATED_KIND = "How to pay is not stated"
# `added_vat` when the operator file records vat_in_price: stated VAT is already in prices.
VAT_IN_PRICE: Literal["in_price"] = "in_price"
# `added_vat` when the operator file records vat_unstated_in_price: prices that give no VAT
# figure already include it, and keep their published figure.
VAT_UNSTATED_IN_PRICE: Literal["unstated_in_price"] = "unstated_in_price"
IN_PRICE_READINGS = (VAT_IN_PRICE, VAT_UNSTATED_IN_PRICE)
VatReading = float | Literal["in_price", "unstated_in_price"] | None
IN_PRICE_NOTE = "including VAT (read as already in the feed's price)"
# Marks a price with VAT this project added under vat_not_stated; vat_footnote explains it.
ADDED_MARK = "*"
ADDED_NOTE = f"including VAT{ADDED_MARK}"
PENNY = Decimal("0.01")
UK = ZoneInfo("Europe/London")
WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass(frozen=True)
class PriceDisplay:
    state: Literal["priced", "free", "unknown"]
    text: str
    reason: str | None = None
    # The VAT rate this project added under vat_not_stated, where text carries ADDED_MARK.
    vat_added: float | None = None


def _decimal(amount: float | Decimal) -> Decimal:
    return amount if isinstance(amount, Decimal) else Decimal(str(amount))


def pence(amount: float | Decimal) -> str:
    """0.45 becomes "45p"; 0.4917 becomes "49.2p"."""
    value = (_decimal(amount) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{value:f}".rstrip("0").rstrip(".") + "p"


def pounds(amount: float | Decimal) -> str:
    """1.5 becomes "£1.50"."""
    return f"£{_decimal(amount).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):f}"


def _span(values: list[Decimal], fmt) -> str:
    low, high = min(values), max(values)
    return fmt(low) if low == high else f"{fmt(low)} to {fmt(high)}"


def _clock(value: str) -> str:
    return "midnight" if value == "00:00" else value


def _days(days: list[str]) -> str:
    chosen = [day for day in WEEK if day in days]
    if len(chosen) == 7:
        return ""
    if chosen == list(WEEK[:5]):
        return "on weekdays"
    if chosen == list(WEEK[5:]):
        return "at weekends"
    names = [day.capitalize() for day in chosen]
    return "on " + (names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}")


def _duration(seconds: int) -> str:
    for size, unit in ((3600, "hour"), (60, "minute"), (1, "second")):
        if seconds % size == 0:
            count = seconds // size
            return f"{count} {unit}" if count == 1 else f"{count} {unit}s"
    raise AssertionError("unreachable")


def conditions(restrictions: TariffRestrictions | None) -> str:
    """When a tariff element applies, in plain words, following OCPI 2.2.1 section 11.4.6."""
    if restrictions is None:
        return ""
    r = restrictions
    parts = []
    start, end = r.start_time, r.end_time
    if start and end and (start, end) not in ALL_DAY:
        parts.append(f"from {_clock(start)} to {_clock(end)}")
    elif start and not end:
        parts.append(f"from {_clock(start)}")
    elif end and not start:
        parts.append(f"until {_clock(end)}")
    if r.day_of_week:
        parts.append(_days(r.day_of_week))
    if r.start_date:
        parts.append(f"from {r.start_date.day} {r.start_date:%B %Y}")
    if r.end_date:
        parts.append(f"before {r.end_date.day} {r.end_date:%B %Y}")
    if r.min_duration:
        parts.append(f"after {_duration(r.min_duration)}")
    if r.max_duration:
        parts.append(f"for the first {_duration(r.max_duration)}")
    if r.min_kwh:
        parts.append(f"after {r.min_kwh:g} kWh")
    if r.max_kwh:
        parts.append(f"for the first {r.max_kwh:g} kWh")
    if r.min_power:
        parts.append(f"while charging at {r.min_power:g} kW or more")
    if r.max_power:
        parts.append(f"while charging below {r.max_power:g} kW")
    if r.min_current:
        parts.append(f"while charging at {r.min_current:g} A or more")
    if r.max_current:
        parts.append(f"while charging below {r.max_current:g} A")
    # Congestion fee extensions (owner's congestion_fees decision, 1 December 2026).
    busy = []
    if r.min_vehicle_soc:
        busy.append(f"the battery is at {r.min_vehicle_soc}% or more")
    if r.min_congestion_threshold:
        busy.append(f"the site is at least {r.min_congestion_threshold}% busy")
    if busy:
        parts.append("when " + " and ".join(busy))
    return " ".join(part for part in parts if part)


def _read_on(tariff: Tariff) -> date:
    # The day, in UK time, the tariff was read from the operator's feed (or the copy made).
    return tariff.provenance.fetched_at.astimezone(UK).date()


def _as_read(element: TariffElement, read_on: date) -> TariffElement:
    # A start date that had passed when the tariff was read no longer limits when the
    # element applies, so it is left out (owner, 15 November 2026). Nor do times that
    # cover the whole day.
    r = element.restrictions
    if r is None:
        return element
    update = {}
    if r.start_date is not None and r.start_date <= read_on:
        update["start_date"] = None
    if (r.start_time, r.end_time) in ALL_DAY:
        update["start_time"] = update["end_time"] = None
    if not update:
        return element
    return element.model_copy(update={"restrictions": r.model_copy(update=update)})


def _charging_elements(tariff: Tariff) -> list[TariffElement]:
    read_on = _read_on(tariff)
    elements = [e for e in tariff.elements if not (e.restrictions and e.restrictions.reservation)]
    if tariff.narrower_first:
        elements = narrower_first(elements)
    elements = [_as_read(e, read_on) for e in elements]
    if tariff.untimed_elements:
        # Every element may apply (ADR 0036), so none is left out as never reached.
        return elements
    # A price said again under conditions that change nothing is said once (ADR 0003).
    elements = days_joined(without_repeats(elements))
    return _one_price(_drop_unreached(elements))


def _week_starts(elements: list[TariffElement]) -> set[int]:
    # Every minute of the week at which one of these elements can start or stop applying.
    starts = {day * MINUTES_IN_DAY for day in range(7)}
    for element in elements:
        r = element.restrictions
        for value in (r.start_time, r.end_time) if r else ():
            if value:
                starts |= {
                    (d * MINUTES_IN_DAY + _minutes(value)) % MINUTES_IN_WEEK for d in range(7)
                }
    return starts


def _whole_week(elements: list[TariffElement]) -> bool:
    # Whether elements limited only by time of day and day of the week together apply at
    # every minute of the week.
    timed = [e for e in elements if _time_restricted_only(e.restrictions)]
    return bool(timed) and all(
        any(_applies_at(e.restrictions, minute) for e in timed) for minute in _week_starts(timed)
    )


def _drop_unreached(elements: list[TariffElement]) -> list[TariffElement]:
    # An element with no conditions after elements that already give each of its kinds of
    # charge at every time of the week never applies (OCPI 2.2.1 uses the first element that
    # matches), so it is left out rather than shown as the price "otherwise" (owner, 1
    # December 2026: Tesla's tariffs end with such an element).
    kept: list[TariffElement] = []
    for element in elements:
        if element.restrictions is None or element.restrictions == TariffRestrictions():
            kinds = {c.type for c in element.price_components}
            if kinds and all(
                _whole_week([e for e in kept if any(c.type == kind for c in e.price_components)])
                for kind in kinds
            ):
                continue
        kept.append(element)
    return kept


MINUTES_IN_DAY = 24 * 60


def _minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def _same_prices(element: TariffElement) -> list[tuple[str, ...]]:
    return sorted(
        (c.type, str(_decimal(c.price)), str(c.vat), str(c.step_size))
        for c in element.price_components
    )


def _time_of_day_only(restrictions: TariffRestrictions | None) -> bool:
    # No condition but a time of day, on every day of the week.
    if restrictions is None:
        return True
    days = set(restrictions.day_of_week)
    rest = restrictions.model_copy(update={"start_time": None, "end_time": None, "day_of_week": []})
    return rest == TariffRestrictions() and (not days or days == set(WEEK))


def _whole_day(elements: list[TariffElement]) -> bool:
    # Whether the elements' times of day together cover every minute of the day. A time that
    # ends before it starts runs past midnight; one that starts when it ends covers nothing.
    covered = [False] * MINUTES_IN_DAY
    for element in elements:
        r = element.restrictions
        start = _minutes(r.start_time) if r and r.start_time else 0
        end = _minutes(r.end_time) if r and r.end_time else MINUTES_IN_DAY
        spans = [(start, end)] if start < end else [(start, MINUTES_IN_DAY), (0, end)]
        if start == end:
            spans = []
        for low, high in spans:
            covered[low:high] = [True] * (high - low)
    return all(covered)


def _one_price(elements: list[TariffElement]) -> list[TariffElement]:
    # Elements with exactly the same prices, split only by time of day, that together cover
    # every minute of every day give one price at all times (owner, 21 November 2026, ADR
    # 0003), so they are read as one element with no conditions.
    if len(elements) < 2:
        return elements
    prices = _same_prices(elements[0])
    if (
        all(_same_prices(e) == prices for e in elements[1:])
        and all(_time_of_day_only(e.restrictions) for e in elements)
        and _whole_day(elements)
    ):
        return [elements[0].model_copy(update={"restrictions": None})]
    return elements


def _reachable(
    elements: list[TariffElement], kind: str, untimed: bool = False
) -> list[tuple[PriceComponent, str]]:
    """Components of one kind that can apply: those before and including the first element
    with no conditions. OCPI uses the first matching element, so later ones never apply.
    For a tariff marked untimed_elements (the owner's decision, ADR 0036) every element may
    apply, at times the feed does not give."""
    if untimed:
        return [(c, "") for e in elements for c in e.price_components if c.type == kind]
    found = []
    for element in elements:
        when = conditions(element.restrictions)
        found += [(c, when) for c in element.price_components if c.type == kind]
        if not when and any(c.type == kind for c in element.price_components):
            break
    return found


def _rate(component: PriceComponent, added_vat: VatReading) -> float | None:
    # The component's own VAT figure, or the rate the owner decided to add when it has none.
    if component.vat is not None or added_vat in IN_PRICE_READINGS:
        return component.vat
    return added_vat


def _published_with_vat(component: PriceComponent, added_vat: VatReading) -> bool:
    # A price that gives no VAT figure, read as already including VAT by the owner's
    # vat_unstated_in_price decision: shown as published.
    return added_vat == VAT_UNSTATED_IN_PRICE and component.vat is None


def _vat_stated(components: list[PriceComponent], added_vat: VatReading = None) -> bool:
    # A zero price is zero with or without VAT, so only priced components decide this.
    return all(
        _rate(c, added_vat) is not None or _published_with_vat(c, added_vat)
        for c in components
        if c.price > 0
    )


def _vat_added(components: list[PriceComponent], added_vat: VatReading) -> bool:
    if added_vat is None or added_vat in IN_PRICE_READINGS:
        return False
    return any(c.vat is None for c in components if c.price > 0)


def _amount(component: PriceComponent, vat_stated: bool, added_vat: VatReading = None) -> Decimal:
    price = _decimal(component.price)
    if vat_stated and _published_with_vat(component, added_vat):
        # Already including VAT, as published (owner, 2 December 2026).
        return price
    rate = _rate(component, added_vat)
    if vat_stated and rate is not None and added_vat != VAT_IN_PRICE:
        price = price * (1 + _decimal(rate) / 100)
    if vat_stated:
        # Including VAT: to the whole penny, as drivers are charged (owner, 14 November 2026).
        return price.quantize(PENNY, rounding=ROUND_HALF_UP)
    return price


def _gbp_problem(tariff: Tariff) -> PriceDisplay | None:
    if tariff.currency != DISPLAY_CURRENCY:
        return PriceDisplay(
            "unknown",
            "Price unknown",
            f"The operator published this tariff in {tariff.currency}, not GBP. "
            "Prices are never converted.",
        )
    return None


def energy_range(
    tariff: Tariff, added_vat: VatReading = None
) -> tuple[Decimal, Decimal, bool] | None:
    """Lowest and highest price per kWh that can apply, in pounds, and whether VAT is
    included. added_vat is the rate from the operator's vat_not_stated decision, or
    VAT_IN_PRICE or VAT_UNSTATED_IN_PRICE from its vat_in_price or vat_unstated_in_price
    decision, if any. None when the tariff is not in GBP
    or gives no energy price."""
    if tariff.currency != DISPLAY_CURRENCY:
        return None
    elements = _charging_elements(tariff)
    vat_stated = _vat_stated([c for e in elements for c in e.price_components], added_vat)
    energy = [
        _amount(c, vat_stated, added_vat)
        for c, _ in _reachable(elements, "energy", tariff.untimed_elements)
    ]
    if not energy:
        return None
    return min(energy), max(energy), vat_stated


MINUTES_IN_WEEK = 7 * MINUTES_IN_DAY
# What a tariff charges per kWh through the week: (minute of the week the price starts,
# Monday 00:00 UK time being 0, and the price, or None when no element gives one then),
# in order from 0. Each price lasts until the next start, or the end of the week.
WeekPrices = list[tuple[int, Decimal | None]]


def _time_restricted_only(restrictions: TariffRestrictions | None) -> bool:
    # No condition but a time of day and days of the week (a minimum of zero is no
    # condition, as conditions() also reads it). A time that runs past midnight on named
    # days is left out: which day it belongs to is not settled by OCPI 2.2.1. One that ends
    # at midnight (00:00) ends with its own day.
    if restrictions is None:
        return True
    rest = restrictions.model_copy(
        update={
            "start_time": None,
            "end_time": None,
            "day_of_week": [],
            **{f: None for f in ZERO_IS_NONE if not getattr(restrictions, f)},
        }
    )
    if rest != TariffRestrictions():
        return False
    start, end = restrictions.start_time, restrictions.end_time
    if start and end and start == end:
        return False
    wraps = bool(start and end and 0 < _minutes(end) < _minutes(start))
    some_days = bool(restrictions.day_of_week) and set(restrictions.day_of_week) != set(WEEK)
    return not (wraps and some_days)


# Minimums that, at zero, always hold.
ZERO_IS_NONE = (
    "min_kwh",
    "min_duration",
    "min_power",
    "min_current",
    "min_vehicle_soc",
    "min_congestion_threshold",
)


def _applies_at(restrictions: TariffRestrictions | None, minute: int) -> bool:
    # Whether an element whose only conditions are a time of day and days of the week applies
    # at this minute of the week (OCPI 2.2.1: the start time is included, the end time not, and
    # an end before the start runs past midnight).
    if restrictions is None:
        return True
    day, time = divmod(minute, MINUTES_IN_DAY)
    if restrictions.day_of_week and WEEK[day] not in restrictions.day_of_week:
        return False
    start = _minutes(restrictions.start_time) if restrictions.start_time else 0
    end = _minutes(restrictions.end_time) if restrictions.end_time else MINUTES_IN_DAY
    return start <= time < end if start <= end else (time >= start or time < end)


def week_prices(tariff: Tariff, added_vat: VatReading = None) -> tuple[WeekPrices, bool] | None:
    """What the tariff charges per kWh at each time of the week, in UK time, and whether VAT
    is included, worked out as energy_range does, so a label can give the price that
    applies at a chosen time (owner, 28 November 2026; ADR 0026). At each minute the first
    element that applies and gives a price per kWh is used, as OCPI 2.2.1 says; a minute
    that no element covers has no price. None when the tariff is not in GBP, gives no price
    per kWh, a price per kWh depends on anything but the time of day and the day of the
    week (such as the length of the session, the energy, the charging speed or dates still
    to come), an element with another price is never the first to apply (then which
    price the operator means at those times is unclear), or the tariff is marked
    untimed_elements (ADR 0036)."""
    if tariff.currency != DISPLAY_CURRENCY or tariff.untimed_elements:
        return None
    elements = _charging_elements(tariff)
    priced: list[TariffElement] = []
    for element in elements:
        if not any(c.type == "energy" for c in element.price_components):
            continue
        if not _time_restricted_only(element.restrictions):
            return None
        priced.append(element)
        if not conditions(element.restrictions):
            break
    if not priced:
        return None
    vat_stated = _vat_stated([c for e in elements for c in e.price_components], added_vat)
    amounts = [
        _amount(next(c for c in e.price_components if c.type == "energy"), vat_stated, added_vat)
        for e in priced
    ]
    starts = _week_starts(priced)
    prices: WeekPrices = []
    used: set[int] = set()
    overruled: set[int] = set()
    for minute in sorted(starts):
        applying = [i for i, e in enumerate(priced) if _applies_at(e.restrictions, minute)]
        energy = amounts[applying[0]] if applying else None
        if applying:
            used.add(applying[0])
            overruled |= {i for i in applying[1:] if amounts[i] != energy}
        if not prices or prices[-1][1] != energy:
            prices.append((minute, energy))
    if overruled - used:
        return None
    return prices, vat_stated


def energy_always(tariff: Tariff) -> bool:
    """Whether the tariff gives a price per kWh whatever the time, speed or amount: an
    element with no conditions has one."""
    reachable = _reachable(_charging_elements(tariff), "energy", tariff.untimed_elements)
    return any(not when for _, when in reachable)


ZERO_PRICE_WITHHELD = (
    "Every price in this tariff is zero, but the repository owner decided not to show it as "
    "free (zero_price_tariffs in the operator file)."
)


DAY_NAMES = tuple(day.capitalize() for day in WEEK)


def _day_group(first: int, last: int) -> str:
    # The days a run of identical days covers, from Monday (0) to Sunday (6).
    if (first, last) == (0, 6):
        return "Every day"
    if (first, last) == (0, 4):
        return "Weekdays"
    if (first, last) == (5, 6):
        return "Weekends"
    if first == last:
        return DAY_NAMES[first]
    joiner = " and " if last == first + 1 else " to "
    return f"{DAY_NAMES[first]}{joiner}{DAY_NAMES[last]}"


def _schedule(week: WeekPrices, fmt, unit: str) -> list[str]:
    """Prices through the week laid out like opening hours (owner, 1 December 2026): a line
    for each run of days with the same prices, then a line for each time of day, with
    neighbouring times at the same price joined. A single minute, left between a time that
    ends at 23:59 or 06:59 and the next one, gets no line of its own when it has no price or
    its price is on another line; the price itself is unchanged (ADR 0043)."""
    days = []
    current = None
    points = iter(week)
    upcoming = next(points, None)
    for day in range(7):
        start_of_day, end_of_day = day * MINUTES_IN_DAY, (day + 1) * MINUTES_IN_DAY
        bands: list[list] = []
        minute = start_of_day
        while True:
            while upcoming is not None and upcoming[0] <= minute:
                current = upcoming[1]
                upcoming = next(points, None)
            if bands and bands[-1][2] == current:
                pass
            else:
                if bands:
                    bands[-1][1] = minute - start_of_day
                bands.append([minute - start_of_day, MINUTES_IN_DAY, current])
            if upcoming is None or upcoming[0] >= end_of_day:
                break
            minute = upcoming[0]
        days.append([tuple(band) for band in bands])
    longer = {price for bands in days for start, end, price in bands if end - start > 1}
    lines = []
    first = 0
    for day in range(1, 8):
        if day < 7 and days[day] == days[first]:
            continue
        lines.append(f"{_day_group(first, day - 1)}:")
        for start, end, price in days[first]:
            if end - start <= 1 and (price is None or price in longer):
                continue
            when = (
                "all day"
                if (start, end) == (0, MINUTES_IN_DAY)
                else f"{_clock(_hhmm(start))} to {_clock(_hhmm(end % MINUTES_IN_DAY))}"
            )
            shown = "no price given" if price is None else f"{fmt(price)} {unit}"
            lines.append(f"{when}: {shown}")
        first = day
    return lines


def _laid_out(week: tuple[WeekPrices, bool] | None, minute_gaps: bool = False) -> bool:
    # Laid out like opening hours only when every time of the week has a price and there is
    # more than one; gaps and a single price read better in a sentence. With minute_gaps
    # (a tariff marked narrower_first, whose overlapping times would contradict each other
    # in a sentence) single minutes with no price are allowed.
    if week is None:
        return False
    ends = [start for start, _ in week[0][1:]] + [MINUTES_IN_WEEK]
    gaps = [end - start for (start, price), end in zip(week[0], ends, strict=True) if price is None]
    if any(gap > 1 or not minute_gaps for gap in gaps):
        return False
    return len({price for _, price in week[0] if price is not None}) > 1


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _free_start(elements: list[TariffElement], kind: str) -> dict[int, int]:
    # A charge that is zero for a first stretch and then priced under the same other
    # conditions (Tesla's congestion fee, free for its first 5 minutes): the index of the
    # priced element and the seconds it is free for, so the price says "after the first".
    found = {}
    for i, element in enumerate(elements[:-1]):
        free = [c for c in element.price_components if c.type == kind]
        r = element.restrictions
        if not free or any(c.price > 0 for c in free) or r is None or not r.max_duration:
            continue
        nxt = elements[i + 1]
        if not any(c.type == kind for c in nxt.price_components):
            continue
        same = r.model_copy(update={"min_duration": None, "max_duration": None})
        if nxt.restrictions is not None and nxt.restrictions == same:
            found[i + 1] = r.max_duration
    return found


def _free_end(elements: list[TariffElement], kind: str) -> dict[int, str]:
    # A charge that stops after some time, in a tariff marked narrower_first: an element
    # with a price, and before it one with none under the same other conditions that starts
    # later in the session. The index of the priced element and when it ends, in the unit its
    # start is given in ("after 735 minutes until 780 minutes").
    found = {}
    for i, element in enumerate(elements):
        r = element.restrictions
        if r is None or not r.min_duration or r.max_duration:
            continue
        if not any(c.type == kind and c.price > 0 for c in element.price_components):
            continue
        ends = [
            other.restrictions.min_duration
            for other in elements[:i]
            if any(c.type == kind and c.price == 0 for c in other.price_components)
            and other.restrictions is not None
            and (other.restrictions.min_duration or 0) > r.min_duration
            and other.restrictions.model_copy(update={"min_duration": r.min_duration}) == r
        ]
        if ends:
            end = min(ends)
            in_minutes = r.min_duration % 3600 and not end % 60
            found[i] = f"{end // 60} minutes" if in_minutes else _duration(end)
    return found


def describe_tariff(
    tariff: Tariff, *, zero_price_withheld: bool = False, added_vat: VatReading = None
) -> PriceDisplay:
    """The price text the map shows for one tariff. zero_price_withheld is True only for a
    tariff the owner names in zero_price_tariffs (ADR 0022). added_vat is the rate from
    the operator's vat_not_stated decision, or VAT_IN_PRICE or VAT_UNSTATED_IN_PRICE from
    its vat_in_price or vat_unstated_in_price decision, if any."""
    problem = _gbp_problem(tariff)
    if problem:
        return problem
    if tariff.price_state == "free_confirmed":
        if zero_price_withheld:
            return PriceDisplay("unknown", "Price unknown", ZERO_PRICE_WITHHELD)
        return PriceDisplay("free", "Free")
    if tariff.price_state == "unknown":
        return PriceDisplay("unknown", "Price unknown", "The tariff has no price components.")

    elements = _charging_elements(tariff)
    if not elements:
        return PriceDisplay(
            "unknown", "Price unknown", "The tariff only gives prices for reservations."
        )
    components = [c for e in elements for c in e.price_components]
    vat_stated = _vat_stated(components, added_vat)
    vat_added = _vat_added(components, added_vat)

    parts = []
    schedule: list[str] = []
    week = week_prices(tariff, added_vat)
    for kind, unit, fmt in (
        ("energy", "per kWh", pence),
        *((k, u, pounds) for k, u in NON_ENERGY_UNITS),
        ("congestion_time", CONGESTION_UNIT, per_minute),
    ):
        reached = _reachable(elements, kind, tariff.untimed_elements)
        laid_out = kind == "energy" and _laid_out(week, tariff.narrower_first)
        if laid_out and any(when for _, when in reached):
            # Prices by time of day and day of the week, laid out like opening hours.
            schedule = _schedule(week[0], fmt, unit)
            continue
        free = _free_start(elements, kind)
        stops = _free_end(elements, kind) if tariff.narrower_first else {}
        starts = {}
        ends = {}
        index = 0
        for position, element in enumerate(elements):
            for c in element.price_components:
                if c.type == kind:
                    starts[index] = free.get(position)
                    ends[index] = stops.get(position)
                    index += 1
        found = []
        for i, (c, when) in enumerate(reached):
            if not (kind == "energy" or c.price > 0):
                continue
            if starts.get(i):
                when = f"after the first {_duration(starts[i])} {when}".strip()
            if ends.get(i):
                when = f"{when} until {ends[i]}"
            found.append((_amount(c, vat_stated, added_vat), when))
        pieces = [f"{fmt(amount)} {unit} {when}" for amount, when in found if when]
        plain = [amount for amount, when in found if not when]
        if plain:
            pieces.append(("otherwise " if pieces else "") + f"{_span(plain, fmt)} {unit}")
        if pieces:
            parts.append(", ".join(pieces))
    if not parts and not schedule:
        return PriceDisplay("unknown", "Price unknown", "No charging price could be shown.")

    vat_note = "including VAT" if vat_stated else "(excluding VAT, VAT not stated)"
    marked = False
    if vat_added:
        vat_note, marked = ADDED_NOTE, True
    elif vat_stated and added_vat in IN_PRICE_READINGS:
        vat_note = IN_PRICE_NOTE
    if schedule:
        # One line each (the details screen keeps line breaks), the VAT note last.
        extras = [f"Plus {part}" for part in parts]
        note = "Prices excluding VAT, VAT not stated" if not vat_stated else f"Prices {vat_note}"
        text = "\n".join([*schedule, *extras, note])
    else:
        # Semicolons separate kinds of charge when a list of conditional prices uses commas.
        joiner = "; plus " if any(", " in part for part in parts) else ", plus "
        text = f"{joiner.join(parts)} {vat_note}"
    if tariff.min_price and added_vat in IN_PRICE_READINGS:
        text += f"; minimum charge {pounds(tariff.min_price)} {IN_PRICE_NOTE}"
    elif tariff.min_price and added_vat is not None:
        minimum = _decimal(tariff.min_price) * (1 + _decimal(added_vat) / 100)
        text += f"; minimum charge {pounds(minimum)} {ADDED_NOTE}"
        marked = True
    elif tariff.min_price:
        text += f"; minimum charge {pounds(tariff.min_price)} excluding VAT"
    rate = added_vat if marked and added_vat not in IN_PRICE_READINGS else None
    return PriceDisplay("priced", text, vat_added=rate)


def vat_footnote(rates: Iterable[float | None]) -> str | None:
    """The one footnote for prices marked "including VAT*" (ADR 0003, amended 28 November
    2026): "* 20% VAT added by this project: the feed does not state VAT." rates are the
    rates added to the prices shown together (PriceDisplay.vat_added); None when none was
    added."""
    found = sorted({rate for rate in rates if rate is not None})
    if not found:
        return None
    figures = " or ".join(f"{rate:g}%" for rate in found)
    return f"{ADDED_MARK} {figures} VAT added by this project: the feed does not state VAT."


class ConnectorPriceLike(Protocol):
    state: str
    energy_low: Decimal | None
    energy_high: Decimal | None
    includes_vat: bool | None


def location_summary(prices: Sequence[ConnectorPriceLike]) -> str:
    """One line about the prices at a location, for the map's list. "Free" only when every
    connector is free_confirmed; a mix says which parts are free, priced or unknown. Only
    energy prices are summarised, so the line starts "Energy"; the details give the rest."""
    if not prices:
        return "Price unknown"
    states = {p.state for p in prices}
    if states == {"free_confirmed"}:
        return "Free (confirmed)"
    energy = [p for p in prices if p.state == "priced" and p.energy_low is not None]
    with_vat = [p for p in energy if p.includes_vat]
    without_vat = [p for p in energy if not p.includes_vat]
    parts = []
    for group, note in (
        (with_vat, "including VAT"),
        (without_vat, "excluding VAT, VAT not stated"),
    ):
        if group:
            low = min(p.energy_low for p in group)
            high = max(p.energy_high for p in group)
            parts.append(f"{_span([low, high], pence)} per kWh {note}")
    if parts:
        parts[0] = f"Energy {parts[0]}"
    elif "priced" in states:
        parts.append("Priced: see details")
    if "free_confirmed" in states:
        parts.append("some connectors free (confirmed)")
    if "unknown" in states:
        parts.append("some prices unknown" if parts else "Price unknown")
    text = "; ".join(parts)
    return text[0].upper() + text[1:]


def tariff_kind(tariff: Tariff) -> str:
    """How a tariff is paid for, from its OCPI type."""
    return TARIFF_KINDS.get(tariff.type or "", UNSTATED_KIND)


# What a tariff marked untimed_elements depends on (ADR 0036).
UNTIMED = "conditions the feed does not give"


def varies_with(tariff: Tariff) -> list[str]:
    """What a tariff's charging price depends on, in plain words, in a fixed order. Empty
    when the same price applies all the time."""
    found: set[str] = {UNTIMED} if tariff.untimed_elements else set()
    for element in _charging_elements(tariff):
        r = element.restrictions
        if r is None:
            continue
        if r.start_time or r.end_time:
            found.add("time of day")
        if r.day_of_week and len(set(r.day_of_week)) < 7:
            found.add("day of the week")
        if r.start_date or r.end_date:
            found.add("date")
        if r.min_duration or r.max_duration:
            found.add("how long the session lasts")
        if r.min_kwh or r.max_kwh:
            found.add("how much energy you use")
        if r.min_power or r.max_power or r.min_current or r.max_current:
            found.add("charging speed")
        if r.min_vehicle_soc:
            found.add("battery level")
        if r.min_congestion_threshold:
            found.add("how busy the site is")
    order = (
        "time of day",
        "day of the week",
        "date",
        "how long the session lasts",
        "how much energy you use",
        "charging speed",
        "battery level",
        "how busy the site is",
        UNTIMED,
    )
    return [item for item in order if item in found]


def varies_text(items: list[str]) -> str | None:
    """ "Price depends on time of day and day of the week." or None."""
    if not items:
        return None
    joined = items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"
    return f"Price depends on {joined}."


class TariffOptionLike(Protocol):
    kind: str
    state: str
    energy_low: Decimal | None
    energy_high: Decimal | None
    includes_vat: bool | None


def comparison(options: Sequence[TariffOptionLike]) -> str | None:
    """A line about which listed tariff has the lowest energy price, or None when that
    cannot be said fairly: fewer than two priced tariffs with an energy price, or prices
    on different VAT bases. Other charges are not compared, and the line says so."""
    priced = [o for o in options if o.state == "priced" and o.energy_low is not None]
    if len(priced) < 2 or len({bool(o.includes_vat) for o in priced}) != 1:
        return None
    vat = "including VAT" if priced[0].includes_vat else "excluding VAT, VAT not stated"
    rest = "Other charges, such as fees per session or per hour, are not compared."
    low = min(o.energy_low for o in priced)
    if all(o.energy_low == o.energy_high == low for o in priced):
        return f"Every priced tariff here charges {pence(low)} per kWh {vat}. {rest}"
    cheapest = [o for o in priced if o.energy_low == low]
    kinds = {o.kind for o in cheapest}
    kind = kinds.pop() if len(kinds) == 1 else UNSTATED_KIND
    which = "" if kind == UNSTATED_KIND else f" ({kind[0].lower()}{kind[1:]})"
    when = " at some times" if all(o.energy_high != low for o in cheapest) else ""
    return f"Lowest energy price listed here: {pence(low)} per kWh {vat}{when}{which}. {rest}"


_UUID = re.compile(r"[_\s-]*[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z][a-z])")
# HTML tags, which OCPI 2.2.1 display text should not carry ("No markup, html etc. allowed").
_MARKUP = re.compile(r"</?[a-z][a-z0-9]*(?:\s[^<>]*)?/?>", re.I)


def readable_name(text: str | None) -> str | None:
    """A tariff description that is easier to read, when the operator's own text looks like
    a system name such as "Tariff_Contactless_Rapid7ab83c27-57b5-...": the trailing id and
    a leading "Tariff" are dropped and the words are split, giving "Contactless rapid".
    HTML tags such as <div> and <br> are taken out, leaving the words between them.
    Text that already reads as words is kept exactly. None when nothing readable is left.
    The original is always published next to it, so nothing the operator said is lost."""
    if text and _MARKUP.search(text):
        text = " ".join(html.unescape(_MARKUP.sub(" ", text)).split())
    if not text:
        return None
    stripped = _UUID.sub("", text.strip())
    if stripped == text.strip() and "_" not in stripped:
        return text.strip()
    stripped = re.sub(r"^tariff(?=[_\s]|$)", "", stripped, flags=re.I)
    parts = [p for p in re.split(r"[_\s]+", stripped) if p]
    words = [
        " ".join(
            w if w.isupper() or any(c.isdigit() for c in w) else w.lower()
            for w in _CAMEL.split(part)
        )
        for part in parts
    ]
    if not words:
        return None
    label = " ".join(words)
    return label[0].upper() + label[1:]


def map_label(
    state: str, lowest: Decimal | None, includes_vat: bool | None, varies: bool
) -> str | None:
    """The short price drawn above a point on the map for one connector (ADR 0026): "Free"
    only for a connector whose price state is free_confirmed, otherwise the lowest price per
    kWh any of its tariffs gives, such as "56p", "from 32.5p" when that price applies only
    in some cases, and "excl. VAT" when VAT is not stated. None when there is no such
    price. Other charges are left out: the details show them."""
    if state == "free_confirmed":
        return "Free"
    if lowest is None:
        return None
    text = f"from {pence(lowest)}" if varies else pence(lowest)
    return text if includes_vat else f"{text} excl. VAT"


def shows_as_zero(amount: float | Decimal) -> bool:
    """Whether a price per kWh would be shown as "0p". Such a price is never put in a label,
    because "0p" reads as free and only free_confirmed is ever called free."""
    return pence(amount) == pence(0)


def plan_label(
    price_per_kwh: Decimal | None, includes_vat: bool | None, only_at_some_times: bool = False
) -> str | None:
    """The short price drawn on the map for a plan the visitor ticked: its fixed price per
    kWh, only when the provider says it includes VAT, marked "from" when the plan applies
    only at some times. None otherwise, and for a price that would show as "0p"."""
    if price_per_kwh is None or includes_vat is not True or shows_as_zero(price_per_kwh):
        return None
    text = pence(price_per_kwh)
    return f"from {text}" if only_at_some_times else text


def map_price_span(low: float, high: float, *, vat_added: bool = False) -> str:
    """Prices per kWh from the map files, in pence including VAT, for the network pages
    (ADR 0042): "84p", or "31p to 78p" when they differ. vat_added marks a price this
    project added VAT to, whose footnote is vat_footnote."""
    text = _span([_decimal(value) / 100 for value in (low, high)], pence)
    return f"{text}{ADDED_MARK}" if vat_added else text


def vat_words(vat_added: bool) -> str:
    """ "including VAT", or "including VAT*" where this project added it and vat_footnote
    explains the mark."""
    return ADDED_NOTE if vat_added else "including VAT"


def map_price_gap(price: float, other: float) -> str:
    """How far one price per kWh from the map files is from another, in pence: "5p more",
    "3p less" or "the same"."""
    gap = _decimal(price) - _decimal(other)
    if gap == 0:
        return "the same"
    return f"{pence(abs(gap) / 100)} {'more' if gap > 0 else 'less'}"


def plan_fee_text(monthly_fee: Decimal | None) -> str:
    """ "£9.99 a month", "No monthly fee" or "Monthly fee not published"."""
    if monthly_fee is None:
        return "Monthly fee not published"
    if monthly_fee == 0:
        return "No monthly fee"
    return f"{pounds(monthly_fee)} a month"


def plan_price_text(
    price_per_kwh: Decimal | None,
    discount_percent: Decimal | None,
    discount_of: str | None,
    includes_vat: bool | None,
) -> str:
    """The price a charging plan gives, as its provider publishes it: a fixed price per kWh
    or a discount off another price. Discounts are never turned into a price here, because
    the price they are taken off is often only shown in the provider's app."""
    if price_per_kwh is not None:
        vat = {True: "including VAT", False: "excluding VAT"}.get(includes_vat, "(VAT not stated)")
        return f"{pence(price_per_kwh)} per kWh {vat}"
    if discount_percent is not None:
        return f"{discount_percent:g}% off {discount_of}"
    return "Price per kWh not published"

"""Which parts of a tariff overlap, and which of two overlapping parts is the narrower one.

OCPI 2.2.1 lists a tariff's elements in order and uses the first whose restrictions hold,
separately for each kind of charge. Some feeds send the same elements in a different order
from day to day, so the order cannot say which one is meant. Where the owner has recorded
narrower_elements_first in the operator file (ADR 0043), an element that applies only in
some of the cases another one covers comes before it, whatever order the feed sends:
67p from 16:00 to 19:59 comes before 56p from 07:00 to 23:59.

One element is narrower than another when every case it covers (time of the week, length of
the session, energy, power, current, dates) is also covered by the other, and not the
reverse. Two elements that overlap with neither inside the other are decided only when a
third one, narrower than both, covers everything they share. A tariff with any other overlap
at different prices is not decided by width, and is read in the order the feed gives.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import combinations
from typing import get_args

from schema.models import DayOfWeek, TariffElement, TariffRestrictions

WEEK: tuple[str, ...] = get_args(DayOfWeek)
MINUTES_IN_DAY = 24 * 60
# Times of day that cover the whole day (owner, 16 November 2026, ADR 0003).
ALL_DAY = (("00:00", "00:00"), ("00:00", "23:59"))
NO_LIMIT = float("inf")
# Each pair of restrictions that sets a lower limit (included) and an upper one (not included).
LIMITS = (
    ("min_duration", "max_duration"),
    ("min_kwh", "max_kwh"),
    ("min_power", "max_power"),
    ("min_current", "max_current"),
    ("min_vehicle_soc", None),
    ("min_congestion_threshold", None),
)


def _minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def _run(start: int, end: int) -> int:
    return ((1 << (end - start)) - 1) << start


def _week(r: TariffRestrictions) -> int:
    # The minutes of the week the restrictions allow, one bit each, Monday 00:00 first. The
    # end time is not included, and an end before the start runs past midnight.
    start, end = r.start_time, r.end_time
    if (start, end) in ALL_DAY:
        start = end = None
    low = _minutes(start) if start else 0
    high = (_minutes(end) if end else 0) or MINUTES_IN_DAY
    if low == high:
        day = 0
    elif low < high:
        day = _run(low, high)
    else:
        day = _run(low, MINUTES_IN_DAY) | _run(0, high)
    days = r.day_of_week or WEEK
    return sum(day << (WEEK.index(name) * MINUTES_IN_DAY) for name in set(days))


@dataclass(frozen=True)
class Reach:
    """The cases an element covers: minutes of the week, and a range for everything else."""

    week: int
    ranges: tuple[tuple[float, float], ...]

    @classmethod
    def of(cls, element: TariffElement) -> "Reach":
        r = element.restrictions or TariffRestrictions()
        ranges = [
            (getattr(r, low) or 0, (high and getattr(r, high)) or NO_LIMIT) for low, high in LIMITS
        ]
        dates = (
            (r.start_date or date.min).toordinal(),
            r.end_date.toordinal() if r.end_date else NO_LIMIT,
        )
        return cls(_week(r), (*ranges, dates))

    def shared(self, other: "Reach") -> "Reach | None":
        """The cases both cover, or None when they never apply together."""
        week = self.week & other.week
        ranges = tuple(
            (max(a[0], b[0]), min(a[1], b[1]))
            for a, b in zip(self.ranges, other.ranges, strict=True)
        )
        if not week or any(low >= high for low, high in ranges):
            return None
        return Reach(week, ranges)

    def covers(self, other: "Reach") -> bool:
        """Whether every case the other covers is covered here too."""
        return not other.week & ~self.week and all(
            a[0] <= b[0] and b[1] <= a[1] for a, b in zip(self.ranges, other.ranges, strict=True)
        )

    @property
    def width(self) -> tuple[float, ...]:
        """Sorts an element before every one that covers all it does and more: then no part of
        this key is larger, and at least one is smaller."""
        limits = [value for low, high in self.ranges for value in (-low, high)]
        return (self.week.bit_count(), *limits)


Priced = tuple[Reach, tuple[float, float | None]]


def _priced(elements: Sequence[TariffElement]) -> dict[str, list[Priced]]:
    # What each element charges for each kind of charge, with the cases it covers.
    kinds: dict[str, list[Priced]] = {}
    for element in elements:
        reach = Reach.of(element)
        for component in element.price_components:
            # Nothing is nothing, with or without a VAT figure.
            price = (component.price, component.vat) if component.price else (0, None)
            kinds.setdefault(component.type, []).append((reach, price))
    return kinds


def overlapping(elements: Sequence[TariffElement]) -> bool:
    """Whether two elements that can apply at the same time price the same kind of charge."""
    return any(
        a.shared(b)
        for priced in _priced(elements).values()
        for (a, _), (b, _) in combinations(priced, 2)
    )


def decided_by_width(elements: Sequence[TariffElement]) -> bool:
    """Whether reading the narrower element first gives one answer in every case, whatever
    order the elements are listed in (see the module's description)."""
    for priced in _priced(elements).values():
        for (a, a_price), (b, b_price) in combinations(priced, 2):
            shared = a.shared(b)
            if a_price == b_price or shared is None or a.covers(b) != b.covers(a):
                continue
            if a.covers(b) or not any(
                c.covers(shared) and a.covers(c) and b.covers(c) for c, _ in priced
            ):
                return False
    return True


def narrower_first(elements: Sequence[TariffElement]) -> list[TariffElement]:
    """The elements with each one before any that covers all its cases and more. The order
    does not depend on the order they are listed in: those of the same width go by their own
    contents, so by start time first."""

    def key(element: TariffElement) -> tuple:
        r = element.restrictions
        prices = sorted(c.model_dump_json() for c in element.price_components)
        return Reach.of(element).width, r.model_dump_json() if r else "", prices

    return sorted(elements, key=key)


def _of_kind(element: TariffElement, kind: str) -> set[tuple]:
    return {(c.price, c.vat, c.step_size) for c in element.price_components if c.type == kind}


def _without(
    elements: Sequence[TariffElement], repeats: Callable[..., bool]
) -> list[TariffElement]:
    # The elements without the price components for which repeats() is true, and without any
    # element then left with none.
    kept = []
    for i, element in enumerate(elements):
        components = [
            c
            for c in element.price_components
            if not repeats(i, c.type, (c.price, c.vat, c.step_size))
        ]
        if components:
            kept.append(element.model_copy(update={"price_components": components}))
    return kept


def without_repeats(elements: Sequence[TariffElement]) -> list[TariffElement]:
    """The elements, in the order they are read, without the prices that change nothing. A
    price is left out when a later element covering all its cases gives the same price for
    the same kind of charge, and none between them that can apply at the same time gives
    another. It is also left out when an earlier one covering all its cases gives the same
    price, because then it is never the first to apply."""
    reaches = [Reach.of(e) for e in elements]

    def said_later(i: int, kind: str, price: tuple) -> bool:
        for j in range(i + 1, len(elements)):
            later = _of_kind(elements[j], kind)
            if not later or reaches[i].shared(reaches[j]) is None:
                continue
            if later != {price}:
                return False
            if reaches[j].covers(reaches[i]):
                return True
        return False

    kept = _without(elements, said_later)
    # What is left is looked at again, so two equal elements never leave each other out.
    left = [Reach.of(e) for e in kept]

    def said_before(i: int, kind: str, price: tuple) -> bool:
        return any(_of_kind(kept[j], kind) == {price} and left[j].covers(left[i]) for j in range(i))

    return _without(kept, said_before)


def days_joined(elements: Sequence[TariffElement]) -> list[TariffElement]:
    """The elements with neighbours that differ only in their days of the week made into one:
    seven that give one price on Monday, on Tuesday and so on become one for every day."""
    joined: list[TariffElement] = []
    for element in elements:
        last = joined[-1] if joined else None
        if last is not None and _but_days(element) and _but_days(last) == _but_days(element):
            days = {*(last.restrictions.day_of_week), *(element.restrictions.day_of_week)}
            named = [] if days == set(WEEK) else [day for day in WEEK if day in days]
            restrictions = last.restrictions.model_copy(update={"day_of_week": named})
            joined[-1] = last.model_copy(update={"restrictions": restrictions})
        else:
            joined.append(element)
    return joined


def _but_days(element: TariffElement) -> tuple | None:
    # What an element charges and when, apart from its days; None, which equals no other
    # element's, when it names no days.
    r = element.restrictions
    if r is None or not r.day_of_week:
        return None
    prices = sorted(c.model_dump_json() for c in element.price_components)
    return prices, r.model_copy(update={"day_of_week": []}).model_dump_json()

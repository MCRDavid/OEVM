"""Pages on what each network charges, for people and search engines (ADR 0042).

    uv run python -m pipeline.build_site --out build    # writes these pages too

- networks/: every network on the map, with the lowest and highest price per kWh at its
  typical site, by charger speed.
- networks/<name>/: one page for each network with a file of notes in networks/<id>.md:
  its prices by charger speed, how they compare with the other networks, prices by time
  of day, other ways to pay, and every site by town.

The site build works every figure out from the map files (pipeline/publish.py), so the
pages change with each daily fetch and need no fetch of their own. A network gets a page
only when someone has written and checked its notes: the pages are few and picked by hand,
never one for every record in the feeds.

Rules:
- Prices are worded by pipeline/pricing.py. Only prices per kWh including VAT are compared.
- A site's price for a charger speed is the lowest price per kWh its feed gives for those
  chargers at any time, and the highest one for paying at the charger. A network's typical
  site is the middle one when its sites are put in order of price: the lowest prices and
  the highest prices are each put in order on their own.
- Networks are compared only where at least MIN_SITES of their sites have a price for that
  speed, and never from a copy an operator sent (ADR 0029), which can be months old. Such a
  copy is listed with its date and said to be a copy.
- Locations the map hides unless asked (ADR 0023) are left out and counted.
- Text from feeds is escaped, and the pages have no scripts and no cookies.
"""

import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from pipeline import documents
from pipeline.pricing import map_price_gap, map_price_span, vat_footnote, vat_words
from pipeline.registry import ROOT
from pipeline.transparency import _e, _link
from schema.operator import OperatorConfig
from schema.published import (
    ConnectorSummary,
    LocationDetail,
    Manifest,
    MapFeature,
    MapLayer,
    OperatorEntry,
    PlansFile,
    WeekBand,
)

NOTES = ROOT / "networks"
FOLDER = "networks"
TITLE = "UK EV charging prices by network"
UK = ZoneInfo("Europe/London")
# A network is compared with others only where this many of its sites have a price.
MIN_SITES = 10
# The cheapest and dearest sites are listed only where sites have more than this many prices.
FEW_PRICES = 5
SITES_LISTED = 5
TOWNS_NAMED = 6
MINUTES_IN_DAY = 24 * 60
WEDNESDAY = 2

PLUGS = {
    "IEC_62196_T2_COMBO": "CCS",
    "IEC_62196_T1_COMBO": "CCS (Combo 1)",
    "CHADEMO": "CHAdeMO",
    "IEC_62196_T2": "Type 2",
    "IEC_62196_T1": "Type 1",
    "DOMESTIC_G": "UK 3-pin plug",
    "TESLA_S": "Tesla",
}

STYLE = """
<style>
td.n, th.n { text-align: right; white-space: nowrap; }
.lead { font-size: 1.1rem; }
.sites td, .sites th { padding: 0.3rem 0.5rem; }
@media (max-width: 40rem) { th, td, .sites th, .sites td { padding: 0.3rem; font-size: 0.85rem; } }
</style>
"""


class NetworksError(ValueError):
    """The network pages cannot be written from these files."""


@dataclass(frozen=True)
class Speed:
    """A range of charger power, split where the map's key and most price surveys split it."""

    name: str
    low: float
    high: float

    def covers(self, kw: float | None) -> bool:
        return kw is not None and self.low <= kw < self.high


SPEEDS = (
    Speed("Under 50 kW", 0, 50),
    Speed("50 to 149 kW (rapid)", 50, 150),
    Speed("150 kW or more (ultra-rapid)", 150, float("inf")),
)

# The names the Department for Transport uses in its charging statistics (ADR 0031).
SPEED_NAMES = (
    "<p>Rapid and ultra-rapid are the names the Department for Transport uses in its charging "
    "statistics. It calls the chargers under 50 kW standard (under 8 kW) or standard plus "
    "(8 kW or more).</p>"
)

# The lowest and highest price per kWh, in pence including VAT.
Span = tuple[float, float]


def site_span(connectors: Iterable[ConnectorSummary], speed: Speed | None = None) -> Span | None:
    """The lowest price these connectors' tariffs give at any time and the highest for paying
    at the charger, for one speed or all. None when no price including VAT is known."""
    prices = [
        (min(c.low, c.ppk), c.ppk)
        for c in connectors
        if (speed is None or speed.covers(c.kw)) and c.low is not None and c.ppk is not None
    ]
    if not prices:
        return None
    return min(low for low, _ in prices), max(high for _, high in prices)


@dataclass(frozen=True)
class SpeedPrices:
    """One network's sites with chargers of one speed."""

    sites: int
    spans: tuple[Span, ...]
    # Sites where every connector of this speed is confirmed free.
    free: int
    # Sites with a price that the feed gives without saying whether VAT is included.
    vat_not_stated: int

    @property
    def typical(self) -> Span | None:
        """The typical site's prices, or None when most of the sites that are not free have
        no known price: the few that do may not be typical."""
        if not self.spans or len(self.spans) * 2 < self.sites - self.free:
            return None
        # A real site's price, never one halfway between two.
        return (
            statistics.median_low(low for low, _ in self.spans),
            statistics.median_low(high for _, high in self.spans),
        )

    @property
    def widest(self) -> Span | None:
        if not self.spans:
            return None
        return min(low for low, _ in self.spans), max(high for _, high in self.spans)


def speed_prices(features: Iterable[MapFeature], speed: Speed) -> SpeedPrices:
    sites = free = vat_not_stated = 0
    spans = []
    for feature in features:
        chosen = [c for c in feature.properties.cons if speed.covers(c.kw)]
        if not chosen:
            continue
        sites += 1
        span = site_span(chosen)
        if span:
            spans.append(span)
        elif all(c.price == "free" for c in chosen):
            free += 1
        elif any(c.lvat is False for c in chosen):
            vat_not_stated += 1
    return SpeedPrices(sites, tuple(spans), free, vat_not_stated)


@dataclass(frozen=True)
class Network:
    """One network's part of the map files."""

    id: str
    entry: OperatorEntry
    # The locations the map shows without being asked.
    features: tuple[MapFeature, ...]
    hidden: int
    prices: Mapping[Speed, SpeedPrices]
    # The VAT rate this project adds to its prices (vat_not_stated), if any.
    vat_added: float | None
    # Whether the owner decided its published prices already include VAT (vat_in_price or
    # vat_unstated_in_price).
    vat_read_in_price: bool

    @property
    def name(self) -> str:
        return self.entry.name

    @property
    def compared(self) -> bool:
        return self.entry.sent_copy is None

    @property
    def with_vat(self) -> str:
        """ "including VAT", marked when this project added it (vat_footnote says so)."""
        return vat_words(self.vat_added is not None)


def read_networks(
    manifest: Manifest, layer: MapLayer, operators: Mapping[str, OperatorConfig]
) -> dict[str, Network]:
    """Every network on the map by its operator id, in order of name."""
    by_operator: dict[str, list[MapFeature]] = defaultdict(list)
    for feature in layer.features:
        by_operator[feature.properties.op].append(feature)
    networks = {}
    for operator_id, entry in sorted(
        manifest.operators.items(), key=lambda item: item[1].name.casefold()
    ):
        every = by_operator.get(operator_id, [])
        shown = tuple(f for f in every if not f.properties.priv and not f.properties.taxi)
        if not shown:
            continue
        config = operators.get(operator_id)
        added = config.vat_not_stated.add_percent if config and config.vat_not_stated else None
        networks[operator_id] = Network(
            id=operator_id,
            entry=entry,
            features=shown,
            hidden=len(every) - len(shown),
            prices={speed: speed_prices(shown, speed) for speed in SPEEDS},
            vat_added=added,
            vat_read_in_price=bool(
                config and (config.vat_in_price or config.vat_unstated_in_price)
            ),
        )
    return networks


def compared(networks: Mapping[str, Network], speed: Speed) -> dict[str, Span]:
    """The typical site's prices of each network with enough priced sites at this speed."""
    found = {}
    for network in networks.values():
        prices = network.prices[speed]
        if network.compared and len(prices.spans) >= MIN_SITES and prices.typical:
            found[network.id] = prices.typical
    return found


# Prices through the day --------------------------------------------------------------------


def _band_price(bands: Sequence[WeekBand], minute: int) -> float | None:
    # The highest price for paying at the charger at this minute of the week.
    return next(band[4] for band in reversed(bands) if band[0] <= minute)


@dataclass(frozen=True)
class Week:
    """What a site charges through the week: the highest price per kWh including VAT among
    its connectors at each time a price changes, Monday 00:00 UK time being minute 0."""

    prices: tuple[tuple[int, float], ...]

    def at(self, minute: int) -> float:
        return next(price for start, price in reversed(self.prices) if start <= minute)

    def day(self, day: int) -> tuple[tuple[int, float], ...]:
        """The prices of one day, from midnight, as minutes of the day."""
        start = day * MINUTES_IN_DAY
        times = [start] + [m for m, _ in self.prices if start < m < start + MINUTES_IN_DAY]
        found: list[tuple[int, float]] = []
        for minute in times:
            price = self.at(minute)
            if not found or found[-1][1] != price:
                found.append((minute - start, price))
        return tuple(found)

    @property
    def same_every_day(self) -> bool:
        return len({self.day(day) for day in range(7)}) == 1


def site_week(
    connectors: Sequence[ConnectorSummary], schedules: Mapping[str, Sequence[WeekBand]]
) -> Week | None:
    """The site's prices through the week, or None when they do not change with the time, or
    are not known at every time."""
    timed = [schedules[c.sch] for c in connectors if c.sch is not None]
    fixed = [c.ppk for c in connectors if c.sch is None and c.ppk is not None]
    if not timed:
        return None
    prices = []
    for minute in sorted({band[0] for bands in timed for band in bands}):
        now = [_band_price(bands, minute) for bands in timed]
        if None in now:
            return None
        prices.append((minute, max([*now, *fixed])))
    return Week(tuple(prices))


def clock(minute: int) -> str:
    minute %= MINUTES_IN_DAY
    return "midnight" if minute == 0 else f"{minute // 60:02d}:{minute % 60:02d}"


def cheapest_time(week: Week) -> str:
    """When the site's lowest price applies, such as "23:00 to 04:00"."""
    if not week.same_every_day:
        return "depends on the day"
    day = week.day(0)
    lowest = min(price for _, price in day)
    ends = [start for start, _ in day[1:]] + [MINUTES_IN_DAY]
    times = [[s, e] for (s, price), e in zip(day, ends, strict=True) if price == lowest]
    if len(times) > 1 and times[0][0] == 0 and times[-1][1] == MINUTES_IN_DAY:
        # One stretch that runs past midnight.
        times[-1][1] = times.pop(0)[1]
    if times == [[0, MINUTES_IN_DAY]]:
        return "all day"
    return ", ".join(f"{clock(start)} to {clock(end)}" for start, end in times)


@dataclass(frozen=True)
class DayRow:
    start: int
    middle: float
    lowest: float
    highest: float


def day_rows(weeks: Sequence[Week], fixed: Sequence[float]) -> list[DayRow]:
    """What the sites charge through a Wednesday: the middle, lowest and highest price from
    each time the middle one changes until the next. fixed holds the prices of the sites
    that charge the same all week."""
    times = sorted({start for week in weeks for start, _ in week.day(WEDNESDAY)})
    rows: list[DayRow] = []
    for minute in times:
        prices = [week.at(WEDNESDAY * MINUTES_IN_DAY + minute) for week in weeks] + list(fixed)
        middle = statistics.median_low(prices)
        if rows and rows[-1].middle == middle:
            last = rows[-1]
            rows[-1] = DayRow(
                last.start, middle, min(last.lowest, *prices), max(last.highest, *prices)
            )
        else:
            rows.append(DayRow(minute, middle, min(prices), max(prices)))
    return rows


# Pages -------------------------------------------------------------------------------------


def slug(operator_id: str) -> str:
    return operator_id.replace("_", "-")


def notes(folder: Path = NOTES) -> dict[str, str]:
    """Each network's hand-written notes (networks/<operator id>.md), by operator id."""
    return {
        path.stem: path.read_text(encoding="utf-8")
        for path in sorted(folder.glob("*.md"))
        if path.name != "README.md"
    }


def _day(value: datetime | date) -> str:
    if isinstance(value, datetime):
        value = value.astimezone(UK).date()
    return f"{value.day} {value:%B %Y}"


def _count(number: int, one: str, many: str | None = None) -> str:
    return f"{number:,} {one if number == 1 else many or one + 's'}"


def _listed(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _table(
    caption: str, heads: Sequence[str], rows: Iterable[Sequence[str]], numbers=(), css=""
) -> str:
    """A table whose cells are HTML already. numbers holds the columns set to the right."""

    def cells(tag: str, values: Sequence[str], scope: str = "") -> str:
        return "".join(
            f"<{tag}{scope}{' class="n"' if i in numbers else ''}>{value}</{tag}>"
            for i, value in enumerate(values)
        )

    body = "".join(f"<tr>{cells('td', row)}</tr>\n" for row in rows)
    head = cells("th", heads, ' scope="col"')
    return (
        f'<div class="table-wrap"><table{css}><caption>{caption}</caption>'
        f"<thead><tr>{head}</tr></thead>\n<tbody>{body}</tbody></table></div>"
    )


def _price_cell(network: Network, prices: SpeedPrices, *, marked: bool = False) -> str:
    """A typical price at one speed. marked puts the mark for VAT this project added beside
    it, for a table where only some networks have it."""
    if not prices.sites:
        return "none"
    parts = []
    if prices.typical:
        parts.append(map_price_span(*prices.typical, vat_added=marked and bool(network.vat_added)))
    elif prices.spans:
        parts.append("mostly unknown")
    elif prices.vat_not_stated:
        parts.append("VAT not stated")
    if prices.free:
        parts.append(f"free at {_count(prices.free, 'site')}")
    return ", ".join(parts) or "unknown"


def _read(network: Network) -> str:
    """When the network's data was read, or when it made the copy it sent."""
    copy = network.entry.sent_copy
    if copy:
        return f"Copy it sent, made {_day(copy.made_at)}"
    return _day(network.entry.fetched_at)


MEASURE = (
    "Each price is for a typical site: the middle one when a network&rsquo;s sites are put in "
    "order of price. Where two prices are shown, they are the lowest price at any time or on any "
    "socket, and the highest price for paying at the charger. All are per kWh and include VAT."
)


def _vat_notes(networks: Iterable[Network]) -> str:
    networks = list(networks)
    footnote = vat_footnote(network.vat_added for network in networks)
    read = [_e(network.name) for network in networks if network.vat_read_in_price]
    return (f"<p>{_e(footnote)}</p>" if footnote else "") + (
        f"<p>Prices from {_listed(read)} are read as already including VAT.</p>" if read else ""
    )


def _extremes(networks: Mapping[str, Network], found: Mapping[str, Span]) -> tuple[str, str]:
    """The lowest and the highest typical price at one speed, each with every network that
    charges it. Networks are placed by the highest price at their typical site."""
    texts = []
    for pick in (min, max):
        price = pick(high for _, high in found.values())
        names = [_e(networks[i].name) for i, (_, high) in found.items() if high == price]
        texts.append(f"{_e(map_price_span(price, price))}: {_listed(names)}")
    return texts[0], texts[1]


def _page_link(network: Network, pages: Iterable[str], up: str) -> str:
    if network.id not in pages:
        return _e(network.name)
    return f'<a href="{up}{slug(network.id)}/">{_e(network.name)}</a>'


def index_page(networks: Mapping[str, Network], pages: Sequence[str], generated: datetime) -> str:
    """networks/: every network on the map, side by side."""
    summary_rows = []
    for speed in SPEEDS:
        found = compared(networks, speed)
        if len(found) < 2:
            continue
        middle = statistics.median_low(high for _, high in found.values())
        summary_rows.append(
            [
                _e(speed.name),
                str(len(found)),
                _e(map_price_span(middle, middle)),
                *_extremes(networks, found),
            ]
        )
    summary = ""
    if summary_rows:
        summary = (
            "<h2>Cheapest and dearest networks</h2>"
            f"<p>Networks with at least {MIN_SITES} priced sites at that speed, placed by the "
            "highest price at their typical site, so a network that is cheaper at night is "
            "placed by its daytime price.</p>"
            + _table(
                "Highest price per kWh at a typical site",
                ("Charger speed", "Networks", "Middle network", "Lowest", "Highest"),
                summary_rows,
                numbers=(1, 2),
            )
        )
    rows = [
        [
            _page_link(network, pages, ""),
            f"{len(network.features):,}",
            *(_price_cell(network, network.prices[speed], marked=True) for speed in SPEEDS),
            _read(network),
        ]
        for network in networks.values()
    ]
    own = [_page_link(networks[i], pages, "") for i in pages if i in networks]
    sites = sum(len(network.features) for network in networks.values())
    body = f"""{STYLE}
<p class="lead">What {_count(len(networks), "network")} with {_count(sites, "site")} on
<a href="../">OEVM&rsquo;s map</a> charge per kWh, side by side, from the open data each one
publishes. Last put together on {_day(generated)}.</p>
{f"<p>See every site and price for {_listed(own)}.</p>" if own else ""}
{summary}
<h2>Every network</h2>
<p>{MEASURE}</p>
{SPEED_NAMES}
{
        _table(
            "Price per kWh at a typical site",
            ("Network", "Sites", *(_e(speed.name) for speed in SPEEDS), "Prices read"),
            rows,
            numbers=(1,),
        )
    }
{_vat_notes(networks.values())}
<h2>What these prices leave out</h2>
<ul>
<li>A network&rsquo;s app or subscription can be cheaper than its open data says, and so can a
charging app that works on several networks. The <a href="../">map</a> lists the ones we know of
for each charger.</li>
<li>Fees per session, for parking or for staying too long are not included. The map shows them for
each charger.</li>
<li>Some networks are not here because we have no data from them. The
<a href="../transparency/">transparency page</a> says which, and why.</li>
<li>A copy an operator sent is not compared above, because its prices may have changed since.</li>
</ul>
<h2>How this page is made</h2>
<p>A program rebuilds this page after each daily fetch, from the open data charge point operators
publish under the Public Charge Point Regulations 2023. Every price and count comes from that data,
worked out the same way for every network. The program was written with an AI assistant&rsquo;s
help, but no AI writes or changes the figures.</p>"""
    return documents.page(
        TITLE,
        body,
        path=f"{FOLDER}/",
        summary=(
            f"What {len(networks)} UK public EV charging networks charge per kWh, side by side, "
            "by charger speed, from their own open data. Rebuilt every day."
        ),
    )


@dataclass(frozen=True)
class Site:
    """One location on a network's own page."""

    feature: MapFeature
    detail: LocationDetail
    week: Week | None

    @property
    def town(self) -> str:
        return " ".join((self.detail.location.address.city or "").split())

    @property
    def name(self) -> str:
        location = self.detail.location
        return " ".join((location.name or location.address.street or "No name given").split())

    @property
    def map_link(self) -> str:
        lon, lat = self.feature.geometry.coordinates
        return f"../../?op={self.feature.properties.op}#16/{lat:.5f}/{lon:.5f}"


def read_sites(data: Path, network: Network, layer: MapLayer) -> list[Site]:
    sites = []
    for feature in network.features:
        key = feature.properties.key
        path = data / "loc" / key[:2] / f"{key}.json"
        try:
            detail = LocationDetail.model_validate_json(path.read_bytes())
        except FileNotFoundError:
            raise NetworksError(f"{path} does not exist") from None
        except ValidationError as exc:
            raise NetworksError(f"{path} is not valid: {exc.errors()[0]['msg']}") from None
        sites.append(Site(feature, detail, site_week(feature.properties.cons, layer.schedules)))
    return sorted(sites, key=lambda s: (not s.town, s.town.casefold(), s.name.casefold()))


def _points(sites: Iterable[Site], speed: Speed) -> int:
    return sum(
        any(speed.covers(c.max_kw) for c in evse.connectors)
        for site in sites
        for evse in site.detail.location.evses
    )


def _speed_table(network: Network, sites: Sequence[Site]) -> str:
    rows = []
    for speed, prices in network.prices.items():
        if not prices.sites:
            continue
        rows.append(
            [
                _e(speed.name),
                f"{prices.sites:,}",
                f"{_points(sites, speed):,}",
                _price_cell(network, prices),
                _e(map_price_span(*prices.widest)) if prices.widest else "unknown",
            ]
        )
    return _table(
        f"{_e(network.name)} prices per kWh, {network.with_vat}",
        ("Charger speed", "Sites", "Chargers", "Typical site", "All sites"),
        rows,
        numbers=(1, 2),
    )


def _comparison(network: Network, networks: Mapping[str, Network]) -> str:
    rows = []
    for speed in SPEEDS:
        found = compared(networks, speed)
        own = found.pop(network.id, None)
        if own is None or not found:
            continue
        others = [high for _, high in found.values()]
        middle = statistics.median_low(others)
        lower = sum(price < own[1] for price in others)
        same = sum(price == own[1] for price in others)
        rows.append(
            [
                _e(speed.name),
                _e(map_price_span(own[1], own[1])),
                _e(map_price_span(middle, middle)),
                _e(map_price_gap(own[1], middle)),
                f"{lower} lower, {len(others) - lower - same} higher"
                + (f", {same} the same" if same else ""),
            ]
        )
    if not rows:
        return ""
    return (
        "<h2>How it compares with other networks</h2>"
        "<p>The highest price per kWh at a typical site, against the other networks on the map "
        f"with at least {MIN_SITES} priced sites at that speed. "
        f'<a href="../">Compare every network</a>.</p>'
        + _table(
            f"Highest price per kWh at a typical site, {network.with_vat}",
            ("Charger speed", _e(network.name), "Middle network", "Difference", "Other networks"),
            rows,
        )
    )


def _through_the_day(network: Network, sites: Sequence[Site]) -> str:
    weeks = [site.week for site in sites if site.week]
    priced = [site for site in sites if site_span(site.feature.properties.cons)]
    if len(weeks) * 2 < len(priced) or not weeks:
        return ""
    fixed = [site_span(s.feature.properties.cons)[1] for s in priced if not s.week]
    rows = day_rows(weeks, fixed)
    ends = [row.start for row in rows[1:]] + [MINUTES_IN_DAY]
    low, high = min(rows, key=lambda r: r.middle), max(rows, key=lambda r: r.middle)
    every_day = all(week.same_every_day for week in weeks)

    def price(value: float) -> str:
        return _e(map_price_span(value, value))

    return (
        "<h2>Prices by time of day</h2>"
        f"<p>{len(weeks)} of the {_count(len(priced), 'site')} with a price charge more at some "
        f"times than at others{'' if every_day else ', and some differ by day'}. The middle "
        f"site charges {price(low.middle)} per kWh at its cheapest and {price(high.middle)} at "
        "its dearest.</p>"
        + _table(
            f"Price per kWh {network.with_vat}, UK time, "
            + ("every day" if every_day else "on a Wednesday"),
            ("Time", "Middle site", "Lowest site", "Highest site"),
            [
                [
                    f"{clock(row.start)} to {clock(end)}",
                    price(row.middle),
                    price(row.lowest),
                    price(row.highest),
                ]
                for row, end in zip(rows, ends, strict=True)
            ],
            numbers=(1, 2, 3),
        )
    )


def _site_link(site: Site) -> str:
    return f'<a href="{_e(site.map_link)}">{_e(site.name)}</a>'


def _cheapest_and_dearest(network: Network, sites: Sequence[Site]) -> str:
    spans = {id(site): site_span(site.feature.properties.cons) for site in sites}
    priced = [site for site in sites if spans[id(site)]]
    if len(set(spans.values()) - {None}) <= FEW_PRICES or len(priced) < 2 * SITES_LISTED:
        return ""
    parts = []
    for title, index, order in (
        ("Lowest prices at any time", 0, 1),
        ("Highest prices at any time", 1, -1),
    ):
        # Every site at the same price as the last one listed is listed too.
        timed = index == 0 and any(site.week for site in priced)
        ranked = sorted(priced, key=lambda s: order * spans[id(s)][index])
        cut = spans[id(ranked[SITES_LISTED - 1])][index]
        chosen = [s for s in ranked if order * spans[id(s)][index] <= order * cut]
        parts.append(
            _table(
                f"{title}, {network.with_vat}",
                ("Price per kWh", "Site", "Town", *(["Cheapest time"] if timed else [])),
                [
                    [
                        _e(map_price_span(*(spans[id(s)][index],) * 2)),
                        _site_link(s),
                        _e(s.town),
                        *([_e(cheapest_time(s.week)) if s.week else ""] if timed else []),
                    ]
                    for s in chosen
                ],
            )
        )
    return "<h2>Cheapest and dearest sites</h2>" + "".join(parts)


def _other_ways_to_pay(network: Network, plans: PlansFile) -> str:
    items = []
    for withheld in plans.withheld:
        if network.id not in withheld.operator_ids:
            continue
        items += [
            f"<li><strong>{_e(c.headline)}</strong> {_e(c.text)} Its own website said so when "
            f"last checked on {_day(c.checked)}: {_link(c.source_url, 'see its prices')}.</li>"
            for c in withheld.cheaper
        ]
    roaming = set()
    for plan in plans.plans:
        if network.id not in plan.operator_ids:
            continue
        if plan.provider_kind == "roaming":
            roaming.add(plan.provider)
            continue
        credit = f" {_e(plan.attribution)}" if plan.attribution else ""
        items.append(
            f"<li><strong>{_e(plan.name)}</strong>: {_e(plan.price_text)}. "
            f"{_e(plan.fee_text)}. From {_link(plan.source_url, 'its own page')}, checked on "
            f"{_day(plan.checked)}.{credit}</li>"
        )
    if roaming:
        names = _listed([_e(name) for name in sorted(roaming, key=str.casefold)])
        items.append(
            f"<li><strong>Apps for several networks</strong>: {names}. Their prices can differ, "
            'and the <a href="../../">map</a> compares the ones that publish them.</li>'
        )
    if not items:
        return ""
    return f"<h2>Other ways to pay</h2><ul>{''.join(items)}</ul>"


def _plugs_and_hours(sites: Sequence[Site]) -> str:
    plugs: Counter[str] = Counter()
    for site in sites:
        for evse in site.detail.location.evses:
            plugs.update({PLUGS.get(c.standard, "Other") for c in evse.connectors})
    points = sum(len(site.detail.location.evses) for site in sites)
    items = [
        f"<li>{_e(plug)}: {_count(number, 'charger')} of {points:,}</li>"
        for plug, number in plugs.most_common()
    ]
    hours = [site.detail.location.opening_hours for site in sites]
    always = sum(bool(h and h.twenty_four_seven) for h in hours)
    unknown = sum(h is None or not (h.twenty_four_seven or h.regular_hours) for h in hours)
    if unknown < len(sites):
        items.append(
            f"<li>Open 24 hours: {_count(always, 'site')} of {len(sites):,}"
            + (f", with no hours given for {unknown:,}" if unknown else "")
            + "</li>"
        )
    return (
        "<h2>Plugs and opening hours</h2><p>As the feed states them. One charger can have "
        f"more than one plug.</p><ul>{''.join(items)}</ul>"
    )


def _towns(sites: Sequence[Site]) -> str:
    towns: dict[str, list[str]] = defaultdict(list)
    for site in sites:
        if site.town:
            towns[site.town.casefold()].append(site.town)
    ranked = sorted(towns.values(), key=lambda names: (-len(names), names[0].casefold()))
    top = [f"{_e(names[0])} ({len(names)})" for names in ranked if len(names) > 1][:TOWNS_NAMED]
    return f" The most are in {_listed(top)}." if len(top) > 1 else ""


def _sites_table(network: Network, sites: Sequence[Site]) -> str:
    speeds = [speed for speed in SPEEDS if network.prices[speed].sites]
    timed = any(site.week for site in sites)
    rows = []
    for site in sites:
        cells = [
            _e(site.town),
            _site_link(site),
            _e(site.detail.location.address.postal_code or ""),
            str(len(site.detail.location.evses)),
        ]
        for speed in speeds:
            prices = speed_prices([site.feature], speed)
            cells.append("" if not prices.sites else _price_cell(network, prices))
        if timed:
            cells.append(_e(cheapest_time(site.week)) if site.week else "")
        rows.append([cell.replace("free at 1 site", "free") for cell in cells])
    heads = ["Town", "Site", "Postcode", "Chargers", *(_e(s.name) for s in speeds)]
    return (
        f'<h2 id="sites">Every {_e(network.name)} site, by town</h2>'
        "<p>Names and towns are as the feed gives them. Each name opens the site on the map, "
        "with its full tariff and latest reported status."
        f"{_towns(sites)}</p>"
        + _table(
            f"Price per kWh {network.with_vat}, by charger speed. Empty where there are none.",
            heads + (["Cheapest time"] if timed else []),
            rows,
            numbers=(3,),
            css=' class="sites"',
        )
    )


def _headline(network: Network, vat: str) -> str:
    """One sentence on what the network charges, for the page's opening and description."""
    spans = [span for prices in network.prices.values() for span in prices.spans]
    if not spans:
        return "Its feed gives no price including VAT."
    low, high = min(s[0] for s in spans), max(s[1] for s in spans)
    if low == high:
        return f"It charges {map_price_span(low, high)} per kWh {vat} at every site."
    return f"It charges {map_price_span(low, high)} per kWh {vat}."


def network_page(
    network: Network,
    networks: Mapping[str, Network],
    sites: Sequence[Site],
    plans: PlansFile,
    markdown: str,
    pages: Sequence[str],
) -> str:
    """networks/<name>/: everything the map files say about one network's prices."""
    up = "../../"
    name = _e(network.name)
    entry = network.entry
    title, checked_notes = documents.render_document(markdown, up)
    if title != network.name:
        raise NetworksError(f"networks/{network.id}.md is titled {title!r}, not {network.name!r}")
    points = sum(len(site.detail.location.evses) for site in sites)
    kept = (
        " The last daily fetch did not get its data, so these are from the one before."
        if entry.kept_from_previous
        else ""
    )
    hidden = (
        f" {_count(network.hidden, 'more site')} marked private, restricted or for taxis only "
        f"{'is' if network.hidden == 1 else 'are'} left out."
        if network.hidden
        else ""
    )
    others = [_page_link(networks[i], pages, "../") for i in pages if i in networks]
    others = [link for i, link in zip(pages, others, strict=False) if i != network.id]
    licence = _link(entry.licence_url, entry.licence) if entry.licence_url else _e(entry.licence)
    facts = f"{_count(len(sites), 'site')} and {_count(points, 'charger')}"
    body = f"""{STYLE}
<p class="lead">{name} has {facts} on OEVM&rsquo;s map of UK public chargers.
{_e(_headline(network, network.with_vat))}</p>
<p>Read from {name}&rsquo;s own open data on {_day(entry.fetched_at)}.{kept}{hidden}
<a href="{up}?op={network.id}">See {name} on the map</a> or
<a href="#sites">go to the list of sites</a>.</p>
<h2>Prices by charger speed</h2>
{_speed_table(network, sites)}
{SPEED_NAMES}
{_vat_notes([network])}
<h2>Good to know</h2>
{checked_notes}
{_comparison(network, networks)}
{_through_the_day(network, sites)}
{_cheapest_and_dearest(network, sites)}
{_other_ways_to_pay(network, plans)}
{_plugs_and_hours(sites)}
<h2>How this page is made</h2>
<p>A program rebuilds this page after each daily fetch from the open data {name} publishes under
the Public Charge Point Regulations 2023. Every price, count and site comes from that data. The
program was written with an AI assistant&rsquo;s help, but no AI writes or changes the figures. The
notes under &ldquo;Good to know&rdquo; were written the same way and checked by the person who runs
this site. {name} does not run, check or endorse this page.</p>
<p class="note">{_e(entry.attribution)} Licence: {licence}. The prices are worked out from it as
<a href="../">the comparison page</a> explains.</p>
{_sites_table(network, sites)}
<p>{f"Other networks: {_listed(others)}. " if others else ""}<a href="../">Compare every
network&rsquo;s prices</a>.</p>"""
    named = network.name.casefold().endswith("charging")
    heading = f"{network.name}{'' if named else ' charging'} prices and UK sites"
    return documents.page(
        heading,
        body,
        up=up,
        back=f'Back to the <a href="{up}">map</a>.',
        path=f"{FOLDER}/{slug(network.id)}/",
        summary=documents.seo.description(
            f"{network.name} has {facts} on this UK map. {_headline(network, 'including VAT')} "
            "See every site and how it compares."
        ),
    )


def outputs(out: Path, operators: Mapping[str, OperatorConfig]) -> dict[Path, str]:
    """Every page by its path in the build folder, from the map files there. None without
    map files: a build of the committed pages alone has nothing to compare."""
    data = out / "data"
    try:
        manifest = Manifest.model_validate_json((data / "manifest.json").read_bytes())
        layer = MapLayer.model_validate_json((data / "locations.geojson").read_bytes())
        plans = PlansFile.model_validate_json((data / "plans.json").read_bytes())
    except FileNotFoundError:
        return {}
    except ValidationError as exc:
        raise NetworksError(f"a map file is not valid: {exc.errors()[0]['msg']}") from None
    networks = read_networks(manifest, layer, operators)
    written = notes()
    unknown = sorted(written.keys() - operators.keys())
    if unknown:
        raise NetworksError(f"no operator is called {unknown[0]!r} (networks/{unknown[0]}.md)")
    pages = [i for i in networks if i in written]
    found = {out / FOLDER / "index.html": index_page(networks, pages, manifest.generated_at)}
    for operator_id in pages:
        network = networks[operator_id]
        found[out / FOLDER / slug(operator_id) / "index.html"] = network_page(
            network, networks, read_sites(data, network, layer), plans, written[operator_id], pages
        )
    return found


def write(out: Path, operators: Mapping[str, OperatorConfig]) -> list[Path]:
    paths = []
    for path, text in outputs(out, operators).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    return paths

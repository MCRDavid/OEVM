"""Pages on public charging in a council area, for people and search engines (ADR 0047).

    uv run python -m pipeline.build_site --out build    # writes these pages too

- areas/: every council area with a page, in order of name.
- areas/<name>/: one page for each area with a file of notes in areas/<name>.md: its
  chargers and prices by speed, the lowest prices, the networks there, its postcode
  districts and every site with chargers of 50 kW or more.

The site build works every figure out from the map files (pipeline/publish.py), as it does
for the network pages (pipeline/networks.py), whose rules on prices hold here too. An area
gets a page only when someone has written and checked its notes: a few, picked by hand.

Rules:
- A location is in an area when its coordinates are inside the area's boundary, never by
  the town or postcode its feed gives.
- Chargers whose status is removed or planned are not counted, and locations the map hides
  unless asked (ADR 0023) are left out and said to be.
- Each page puts the Department for Transport's (DfT) count for the area beside this map's
  and says that this map is not complete. Areas are listed by name and never ranked, because
  how much of an area this map covers differs from one to the next.
- Text from feeds is escaped, and the pages have no scripts and no cookies.

Boundaries come from the Office for National Statistics (ONS) and are kept in
pipeline/data/council-areas.json, for the areas with notes only. After adding a notes file,
download the boundaries as GeoJSON and make that file again, by hand:

    uv run python -m pipeline.council_areas --boundaries <geojson> --checked <date>

DATA_LICENCES.md has their source, licence and the address to download them from.
"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from functools import cached_property
from pathlib import Path

from pydantic import ValidationError

from pipeline import dft, documents, networks, seo, uk_numbers
from pipeline.dft import CHARGERS, RAPID_CHARGERS, Statistics
from pipeline.geography import _build, _inside
from pipeline.networks import (
    MIN_SITES,
    SPEEDS,
    Network,
    NetworksError,
    Site,
    Speed,
    SpeedPrices,
    _count,
    _day,
    _listed,
    _page_link,
    _price_cell,
    _read,
    _table,
    _vat_notes,
    cheapest_time,
    read_networks,
    read_sites,
    site_span,
    speed_prices,
)
from pipeline.pricing import map_price_span
from pipeline.registry import ROOT
from pipeline.transparency import _e, _link
from schema.operator import OperatorConfig
from schema.published import Manifest, MapLayer

BOUNDARIES = ROOT / "pipeline" / "data" / "council-areas.json"
NOTES = ROOT / "areas"
FOLDER = "areas"
TITLE = "EV charging by council area"

# What the feed says is not there yet, or not there any more.
NOT_THERE = frozenset({"planned", "removed"})
OUT_OF_SERVICE = frozenset({"out_of_order", "inoperative"})
UNDER_50 = Speed("Under 50 kW", 0, 50)
FROM_50 = Speed("50 kW or more", 50, float("inf"))
# Rows in a table of the lowest prices, and how many sites one row names.
LOWEST_ROWS = 5
SITES_NAMED = 3
# A postcode's first half, from a whole postcode (with or without its space) or on its own.
DISTRICT = re.compile(r"([A-Z]{1,2}[0-9][A-Z0-9]?)(?: ?[0-9][A-Z]{2})?")
NO_POSTCODE = "Not given"


class CouncilAreasError(ValueError):
    """The council area pages cannot be written from these files."""


@dataclass(frozen=True)
class Area:
    """One council area with a page."""

    # The page's folder and its notes file, such as "glasgow".
    slug: str
    # What the page calls it, such as "Glasgow", and its name in the statistics.
    name: str
    official: str
    code: str
    polygons: tuple
    markdown: str

    @cached_property
    def outline(self):
        return _build(self.code, self.polygons)

    def holds(self, lon: float, lat: float) -> bool:
        return _inside(self.outline, lon, lat)

    @property
    def map_link(self) -> str:
        west, south, east, north = self.outline.bounds
        return f"#11/{(south + north) / 2:.4f}/{(west + east) / 2:.4f}"


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def notes(folder: Path = NOTES) -> dict[str, str]:
    """Each area's hand-written notes (areas/<name>.md), by the file's name."""
    return {
        path.stem: path.read_text(encoding="utf-8")
        for path in sorted(folder.glob("*.md"))
        if path.name != "README.md"
    }


def match(stem: str, names: Mapping[str, str]) -> str:
    """The code of the area a notes file is about: the one with that name, or the only one
    whose name starts with it, so that glasgow.md is for "Glasgow City"."""
    same = [code for code, name in names.items() if slug(name) == stem]
    found = same or [code for code, name in names.items() if slug(name).startswith(f"{stem}-")]
    if len(found) != 1:
        raise CouncilAreasError(f"areas/{stem}.md matches {len(found)} council areas, not one")
    return found[0]


def read_areas(written: Mapping[str, str], boundaries: Path = BOUNDARIES) -> list[Area]:
    """Every area with notes, in order of name."""
    held = json.loads(boundaries.read_text(encoding="utf-8"))["areas"]
    names = {code: area["name"] for code, area in held.items()}
    areas = []
    for stem, markdown in written.items():
        code = match(stem, names)
        title, _ = documents.render_document(markdown, "../../")
        if slug(title) != stem:
            raise CouncilAreasError(f"areas/{stem}.md is titled {title!r}")
        areas.append(Area(stem, title, names[code], code, held[code]["polygons"], markdown))
    return sorted(areas, key=lambda area: area.name.casefold())


# What is there ------------------------------------------------------------------------------


def chargers(site: Site) -> list:
    """The site's chargers, without those its feed says are planned or removed."""
    return [e for e in site.detail.location.evses if e.status not in NOT_THERE]


def power(evse) -> float | None:
    """The most power a charger's fastest connector can give, as DfT counts it."""
    return max((c.max_kw for c in evse.connectors if c.max_kw), default=None)


def district(postcode: str | None) -> str:
    found = DISTRICT.fullmatch(" ".join((postcode or "").upper().split()))
    return found[1] if found else NO_POSTCODE


@dataclass(frozen=True)
class Found:
    """What the map files hold for one council area."""

    area: Area
    # Each network there, holding only its sites in the area.
    networks: Mapping[str, Network]
    sites: tuple[tuple[Network, Site], ...]
    hidden: int

    @cached_property
    def powers(self) -> list[float | None]:
        return [power(evse) for _, site in self.sites for evse in chargers(site)]

    def count(self, speed: Speed) -> int:
        return sum(speed.covers(kw) for kw in self.powers)

    def at(self, speed: Speed) -> list[tuple[Network, Site]]:
        """The sites with a charger of this speed."""
        return [
            (network, site)
            for network, site in self.sites
            if any(speed.covers(power(evse)) for evse in chargers(site))
        ]

    def prices(self, speed: Speed) -> SpeedPrices:
        """Without copies operators sent, whose prices may be months old (ADR 0029)."""
        return speed_prices((s.feature for n, s in self.at(speed) if n.compared), speed)


def find(
    area: Area, every: Mapping[str, Network], layer: MapLayer, data: Path, hidden: int
) -> Found:
    here, sites = {}, []
    for network in every.values():
        inside = tuple(f for f in network.features if area.holds(*f.geometry.coordinates))
        if not inside:
            continue
        kept = [
            s for s in read_sites(data, replace(network, features=inside), layer) if chargers(s)
        ]
        if not kept:
            continue
        here[network.id] = replace(network, features=tuple(s.feature for s in kept))
        sites += [(here[network.id], site) for site in kept]
    sites.sort(key=lambda found: (found[1].name.casefold(), found[0].name.casefold()))
    return Found(area, here, tuple(sites), hidden)


def typical(prices: SpeedPrices) -> str:
    """The typical site's price, or why there is none."""
    if len(prices.spans) < MIN_SITES:
        return "too few priced sites"
    return _e(map_price_span(*prices.typical)) if prices.typical else "mostly unknown"


def uk_prices(every: Mapping[str, Network], speed: Speed) -> SpeedPrices:
    """The prices of every site on the map with this speed."""
    held = [network.prices[speed] for network in every.values() if network.compared]
    return SpeedPrices(
        sites=sum(prices.sites for prices in held),
        spans=tuple(span for prices in held for span in prices.spans),
        free=sum(prices.free for prices in held),
        vat_not_stated=sum(prices.vat_not_stated for prices in held),
    )


# Parts of a page ----------------------------------------------------------------------------


def _site_link(site: Site) -> str:
    lon, lat = site.feature.geometry.coordinates
    return f'<a href="../../#16/{lat:.5f}/{lon:.5f}">{_e(site.name)}</a>'


def _official(statistics: Statistics, area: Area, key: str) -> float | None:
    councils = statistics.councils
    return councils.on(councils.newest).get((area.code, area.official, key))


def _completeness(found: Found, statistics: Statistics) -> str:
    """This map's count beside DfT's, and why they differ."""
    area, table = found.area, statistics.councils
    total, rapid = (_official(statistics, area, key) for key in (CHARGERS, RAPID_CHARGERS))
    missing = (
        "Not every network is on this map, and the "
        '<a href="../../transparency/">transparency page</a> says which ones are missing and why.'
    )
    if not total:
        return f"<h2>How complete this is</h2><p>{missing}</p>"
    own = len(found.powers)
    beside = f"about {own / total:.0%} of that number" if own <= total else "more than that number"
    if own == total:
        beside = "the same number"
    of_rapid = f", {rapid:,.0f} of them 50 kW or more" if rapid is not None else ""
    return (
        "<h2>How complete this is</h2>"
        f"<p>The Department for Transport (DfT) counted {total:,.0f} public chargers in "
        f"{_e(area.official)} on {_day(table.newest)}{of_rapid}. This map has {own:,}, which is "
        f"{beside}, and {found.count(FROM_50):,} of them are 50 kW or more. The two counts are for "
        "different dates and are "
        '<a href="../../findings/two-counts-compared/">made in different ways</a>. '
        f"{missing} The share differs from one council area to the next, so this map&rsquo;s "
        "count does not show which areas have more chargers.</p>"
        f"{uk_numbers._notes(table, [table.newest])}"
    )


def _speed_table(found: Found, every: Mapping[str, Network]) -> str:
    rows = []
    for speed in SPEEDS:
        prices = found.prices(speed)
        rows.append(
            [
                _e(speed.name),
                f"{len(found.at(speed)):,}",
                f"{found.count(speed):,}",
                typical(prices) if found.at(speed) else "none",
                _e(map_price_span(*prices.widest)) if prices.widest else "",
                typical(uk_prices(every, speed)),
            ]
        )
    unknown = sum(kw is None for kw in found.powers)
    return (
        _table(
            "Price per kWh, including VAT",
            (
                "Charger speed",
                "Sites",
                "Chargers",
                f"Typical site in {_e(found.area.name)}",
                f"All sites in {_e(found.area.name)}",
                "Typical site on the whole map",
            ),
            rows,
            numbers=(1, 2),
        )
        + "<p>The typical site is the middle one when sites are put in order of price. Where two "
        "prices are shown, they are the lowest at any time or on any socket, and the highest for "
        "paying at the charger. Free sites are not in the prices. A charger counts once, at the "
        "most power it can give"
        + (f"; the feeds give no power for {unknown:,} more" if unknown else "")
        + ".</p>"
    )


def _sent_copies(found: Found) -> str:
    """Which networks' data is a copy they sent (ADR 0029)."""
    copies = [_e(n.name) for n in found.networks.values() if not n.compared]
    if not copies:
        return ""
    return (
        f"<p>The data for {_listed(copies)} comes from "
        f"{'a copy it' if len(copies) == 1 else 'copies they'} sent, so the prices may have "
        "changed since. They are in the table of networks, with the date, but not in the other "
        "prices here.</p>"
    )


def _lowest(found: Found, speed: Speed) -> str:
    """The lowest prices at one speed, one row for each price a network charges."""
    groups: dict[tuple[float, str], list[Site]] = defaultdict(list)
    for network, site in found.at(speed):
        working = [c for c in site.feature.properties.cons if speed.covers(c.kw) and not c.out]
        if not network.compared or not working:
            continue
        span = site_span(working)
        if span:
            groups[span[0], network.id].append(site)
        elif all(c.price == "free" for c in working):
            groups[0.0, network.id].append(site)
    rows = []
    for (price, operator_id), sites in sorted(
        groups.items(), key=lambda item: (item[0][0], found.networks[item[0][1]].name.casefold())
    )[:LOWEST_ROWS]:
        network = found.networks[operator_id]
        times = {cheapest_time(site.week) if site.week and price else "" for site in sites}
        rows.append(
            [
                "Free"
                if not price
                else _e(map_price_span(price, price, vat_added=bool(network.vat_added))),
                _e(network.name),
                _listed([_site_link(site) for site in sites])
                if len(sites) <= SITES_NAMED
                else _count(len(sites), "site"),
                _e(times.pop()) if len(times) == 1 else "depends on the site",
            ]
        )
    if not rows:
        return ""
    timed = any(row[3] for row in rows)
    return _table(
        f"Lowest prices per kWh, {speed.name[0].lower()}{speed.name[1:]}",
        ("Price", "Network", "Where", *(["Cheapest time"] if timed else [])),
        [row if timed else row[:3] for row in rows],
    )


def _network_table(found: Found, pages: Sequence[str]) -> str:
    count = Counter()
    for network, site in found.sites:
        count[network.id] += len(chargers(site))
    rows = [
        [
            _page_link(network, pages, "../../networks/"),
            f"{len(network.features):,}",
            f"{count[network.id]:,}",
            *(_price_cell(network, speed_prices(network.features, s), marked=True) for s in SPEEDS),
            _read(network),
        ]
        for network in sorted(
            found.networks.values(), key=lambda n: (-count[n.id], n.name.casefold())
        )
    ]
    return _table(
        f"Price per kWh at a typical site of each network in {_e(found.area.name)}, including VAT",
        ("Network", "Sites", "Chargers", *(_e(speed.name) for speed in SPEEDS), "Prices read"),
        rows,
        numbers=(1, 2),
    )


def _districts(found: Found) -> str:
    sites, points, rapid = Counter(), Counter(), Counter()
    for _, site in found.sites:
        place = district(site.detail.location.address.postal_code)
        powers = [power(evse) for evse in chargers(site)]
        sites[place] += 1
        points[place] += len(powers)
        rapid[place] += sum(FROM_50.covers(kw) for kw in powers)

    def order(place: str) -> tuple:
        letters, digits = re.match(r"([A-Z]+)([0-9]*)", place.upper()).groups()
        return place == NO_POSTCODE, letters, int(digits or 0), place

    return _table(
        f"Chargers in {_e(found.area.name)} by postcode district",
        ("District", "Sites", "Chargers", "50 kW or more"),
        [
            [_e(place), f"{sites[place]:,}", f"{points[place]:,}", f"{rapid[place]:,}"]
            for place in sorted(sites, key=order)
        ],
        numbers=(1, 2, 3),
    )


def _statuses(found: Found) -> str:
    statuses = Counter(evse.status for _, site in found.sites for evse in chargers(site))
    broken = sum(statuses[status] for status in OUT_OF_SERVICE)
    unknown = statuses["unknown"]
    total = len(found.powers)
    return (
        f"<p>When the feeds were read, they reported {broken:,} of the {total:,} chargers as out "
        f"of service, and gave no known status for {unknown:,}. The map shows the latest "
        "status we have for each charger.</p>"
    )


def _rapid_sites(found: Found) -> str:
    here = found.at(FROM_50)
    if not here:
        return ""
    timed = any(site.week for _, site in here)
    rows = [
        [
            _site_link(site),
            _e(network.name),
            _e(site.detail.location.address.postal_code or ""),
            str(sum(FROM_50.covers(power(evse)) for evse in chargers(site))),
            _price_cell(network, speed_prices([site.feature], FROM_50), marked=True).replace(
                "free at 1 site", "free"
            ),
            *([_e(cheapest_time(site.week)) if site.week else ""] if timed else []),
        ]
        for network, site in here
    ]
    name = _e(found.area.name)
    return (
        f'<h2 id="sites">Every site in {name} with chargers of 50 kW or more</h2>'
        "<p>Names and postcodes are as the feeds give them. Each name opens the place on the map, "
        "with its full tariff and latest reported status.</p>"
        + _table(
            "Price per kWh including VAT, by name",
            (
                "Site",
                "Network",
                "Postcode",
                "Chargers",
                "Price",
                *(["Cheapest time"] if timed else []),
            ),
            rows,
            numbers=(3,),
            css=' class="sites"',
        )
    )


def _credits(found: Found, statistics: Statistics) -> str:
    feeds = "".join(
        f"<li>{_e(n.entry.attribution)} Licence: "
        f"{_link(n.entry.licence_url, n.entry.licence)}.</li>"
        for n in found.networks.values()
    )
    table = statistics.councils
    return (
        "<details><summary>Data sources and credits</summary><ul>"
        f"{feeds}"
        f"<li>DfT&rsquo;s count: {_link(table.page_url, table.title)}. Contains public sector "
        f"information licensed under the {_link(statistics.licence_url, statistics.licence)}. DfT "
        "names Zapmap as the source of its charger figures.</li>"
        "<li>Council area boundaries: Source: Office for National Statistics licensed under the "
        "Open Government Licence v.3.0. Contains OS data &copy; Crown copyright and database "
        "right 2026.</li></ul></details>"
    )


# Pages --------------------------------------------------------------------------------------


def _facts(found: Found) -> str:
    return (
        f"{_count(len(found.powers), 'public charger')} in {found.area.name}, at "
        f"{_count(len(found.sites), 'site')} on {_count(len(found.networks), 'network')}"
    )


def _read_on(found: Found) -> str:
    days = sorted(
        {
            n.entry.fetched_at.astimezone(networks.UK).date()
            for n in found.networks.values()
            if n.compared
        }
    )
    if not days:
        return ""
    when = _day(days[-1]) if len(days) == 1 else f"{_day(days[0])} to {_day(days[-1])}"
    return f"Read from the networks&rsquo; own open data on {when}."


def area_page(
    found: Found,
    others: Sequence[Area],
    every: Mapping[str, Network],
    statistics: Statistics,
    pages: Sequence[str],
) -> str:
    """areas/<name>/: what the map files say about charging in one council area."""
    area, up = found.area, "../../"
    name = _e(area.name)
    _, checked_notes = documents.render_document(area.markdown, up)
    lowest = _lowest(found, FROM_50) + _lowest(found, UNDER_50)
    hidden = (
        f" {_count(found.hidden, 'more site')} marked private, restricted or for taxis only "
        f"{'is' if found.hidden == 1 else 'are'} left out."
        if found.hidden
        else ""
    )
    links = [f'<a href="../{other.slug}/">{_e(other.name)}</a>' for other in others]
    body = f"""{networks.STYLE}
<p class="lead">OEVM&rsquo;s map shows {_e(_facts(found))}. {found.count(FROM_50):,} of the
chargers are rapid or ultra-rapid (50 kW or more).</p>
<p>{_read_on(found)}{hidden} <a href="{up}{area.map_link}">See {name} on the map</a> or
<a href="#sites">go to the list of rapid sites</a>.</p>
<h2>Prices by charger speed</h2>
{_speed_table(found, every)}
{_vat_notes(found.networks.values())}
{_sent_copies(found)}
{
        "<h2>Lowest prices</h2><p>The lowest price at any time, leaving out chargers reported out "
        "of service. Some need the network&rsquo;s own app, and some sites are for customers only "
        "or charge for parking. The map has the details for each one.</p>" + lowest
        if lowest
        else ""
    }
<h2>Good to know</h2>
{checked_notes}
{_completeness(found, statistics)}
<h2>Networks in {name}</h2>
{_network_table(found, pages)}
<h2>Where the chargers are</h2>
<p>By the first half of the postcode each feed gives. Only the part of a district inside the
council area is counted.</p>
{_districts(found)}
{_statuses(found)}
{_rapid_sites(found)}
<h2>How this page is made</h2>
<p>A program rebuilds this page after each daily fetch, from the open data charge point operators
publish under the Public Charge Point Regulations 2023. A charger is counted here when its
coordinates are inside the council area&rsquo;s boundary. The program was written with an AI
assistant&rsquo;s help, but no AI writes or changes the figures. The notes under &ldquo;Good to
know&rdquo; were written the same way and checked by the person who runs this site. No council or
network runs, checks or endorses this page.</p>
{_credits(found, statistics)}
<p>{f"Other council areas: {_listed(links)}. " if links else ""}<a href="{up}networks/">Compare
every network&rsquo;s prices</a>.</p>"""
    return documents.page(
        f"EV charging in {area.name}: chargers and prices",
        body,
        up=up,
        back=f'Back to the <a href="{up}">map</a>.',
        path=f"{FOLDER}/{area.slug}/",
        summary=seo.description(
            f"{_facts(found)}. See prices by charger speed, the lowest prices and every rapid site."
        ),
    )


def index_page(found: Sequence[Found], statistics: Statistics) -> str:
    """areas/: every area with a page, by name."""
    newest = statistics.councils.newest
    rows = []
    for here in found:
        total = _official(statistics, here.area, CHARGERS)
        rows.append(
            [
                f'<a href="{here.area.slug}/">{_e(here.area.name)}</a>',
                f"{len(here.networks):,}",
                f"{len(here.powers):,}",
                f"{total:,.0f}" if total else "not available",
                *(typical(here.prices(speed)) for speed in SPEEDS),
            ]
        )
    body = f"""{networks.STYLE}
<p class="lead">Public chargers and their prices in a few council areas, from the open data charging
networks publish. More areas may follow.</p>
{
        _table(
            "Council areas, by name, with the price per kWh at a typical site including VAT",
            (
                "Council area",
                "Networks",
                "Chargers on this map",
                f"DfT&rsquo;s count, {_day(newest)}",
                *(_e(speed.name) for speed in SPEEDS),
            ),
            rows,
            numbers=(1, 2, 3),
        )
    }
<p>The Department for Transport (DfT) counts chargers from a different source and on a different
date. Not every network is on this map, and the share that is differs from one area to the next, so
this map&rsquo;s count does not show which areas have more chargers. DfT&rsquo;s figures come from
{_link(statistics.councils.page_url, statistics.councils.title)}, whose source is Zapmap, under the
{_link(statistics.licence_url, statistics.licence)}. The
<a href="../uk-charging-in-numbers/">UK charging in numbers</a> page has its figures for the whole
country.</p>
<p>The typical site is the middle one when an area&rsquo;s sites are put in order of price. Where
two prices are shown, they are the lowest at any time or on any socket, and the highest for paying
at the charger.</p>
<h2>How these pages are made</h2>
<p>A program rebuilds them after each daily fetch. It was written with an AI assistant&rsquo;s help,
but no AI writes or changes the figures. Council area boundaries: Source: Office for National
Statistics licensed under the Open Government Licence v.3.0. Contains OS data &copy; Crown copyright
and database right 2026.</p>
<p><a href="../networks/">Compare every network&rsquo;s prices</a>.</p>"""
    named = _listed([here.area.name for here in found]) if found else "UK council areas"
    return documents.page(
        TITLE,
        body,
        path=f"{FOLDER}/",
        summary=seo.description(
            f"Public EV chargers and what they cost in {named}, from charging networks' own open "
            "data. Rebuilt every day."
        ),
    )


def outputs(out: Path, operators: Mapping[str, OperatorConfig]) -> dict[Path, str]:
    """Every page by its path in the build folder, or none without map files there."""
    data = out / "data"
    try:
        manifest = Manifest.model_validate_json((data / "manifest.json").read_bytes())
        layer = MapLayer.model_validate_json((data / "locations.geojson").read_bytes())
    except FileNotFoundError:
        return {}
    except ValidationError as exc:
        raise CouncilAreasError(f"a map file is not valid: {exc.errors()[0]['msg']}") from None
    statistics = dft.newest_copy(out / dft.FILE)
    every = read_networks(manifest, layer, operators)
    network_pages = [i for i in every if i in networks.notes()]
    unseen = [f for f in layer.features if f.properties.priv or f.properties.taxi]
    found = []
    for area in read_areas(notes()):
        hidden = sum(area.holds(*f.geometry.coordinates) for f in unseen)
        try:
            here = find(area, every, layer, data, hidden)
        except NetworksError as exc:
            raise CouncilAreasError(str(exc)) from None
        # An area with nothing on the map has no page until it has.
        if here.sites:
            found.append(here)
    texts = {out / FOLDER / "index.html": index_page(found, statistics)}
    for here in found:
        others = [other.area for other in found if other is not here]
        texts[out / FOLDER / here.area.slug / "index.html"] = area_page(
            here, others, every, statistics, network_pages
        )
    return texts


def write(out: Path, operators: Mapping[str, OperatorConfig]) -> list[Path]:
    paths = []
    for path, text in outputs(out, operators).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    return paths


# Boundaries, by hand ------------------------------------------------------------------------


def boundaries(geojson: Mapping, stems: Iterable[str], checked: date) -> dict:
    """The file of boundaries for the areas with notes, from ONS's GeoJSON."""
    held = {}
    for feature in geojson["features"]:
        properties = feature["properties"]
        # The field's name starts with the year, such as LAD26CD.
        code = next(v for k, v in properties.items() if re.fullmatch(r"LAD\d\dCD", k))
        name = next(v for k, v in properties.items() if re.fullmatch(r"LAD\d\dNM", k))
        shape = feature["geometry"]
        parts = shape["coordinates"] if shape["type"] == "MultiPolygon" else [shape["coordinates"]]
        held[code] = {
            "name": name,
            "polygons": [[[[round(x, 5), round(y, 5)] for x, y in r] for r in p] for p in parts],
        }
    names = {code: area["name"] for code, area in held.items()}
    wanted = sorted(match(stem, names) for stem in stems)
    return {
        "about": "Boundaries of the council areas with a page (areas/), by ONS code, "
        "generalised to 20 metres. Made by pipeline/council_areas.py.",
        "credit": "Source: Office for National Statistics licensed under the Open Government "
        "Licence v.3.0. Contains OS data \N{COPYRIGHT SIGN} Crown copyright and database right "
        "2026.",
        "checked": checked.isoformat(),
        "areas": {code: held[code] for code in wanted},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.council_areas", description=__doc__)
    parser.add_argument("--boundaries", type=Path, required=True, help="ONS's GeoJSON file")
    parser.add_argument("--checked", type=date.fromisoformat, required=True, help="when read")
    args = parser.parse_args(argv)
    try:
        geojson = json.loads(args.boundaries.read_text(encoding="utf-8"))
        made = boundaries(geojson, notes(), args.checked)
    except CouncilAreasError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    BOUNDARIES.write_text(
        json.dumps(made, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    print(f"{BOUNDARIES.relative_to(ROOT)}: {len(made['areas'])} council areas")
    return 0


if __name__ == "__main__":
    sys.exit(main())

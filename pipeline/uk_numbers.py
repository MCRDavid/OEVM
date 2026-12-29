"""The "UK public EV charging in numbers" page, from DfT's statistics (ADR 0045).

    uv run python -m pipeline.build_site --out build    # writes this page too

uk-charging-in-numbers/ shows the Department for Transport's official figures: how many
public chargers the UK has and had each month, by country and region, speed, kind of
place, near England's main roads, and electric vehicles per charger. pipeline/dft.py
reads the figures; the site build writes the page from the newest copy, so it changes by
itself after DfT publishes.

Rules:
- The figures are DfT's, not this map's, and the page says so first. None of them is
  compared, added to or mixed with the operator data on the map.
- DfT's notes come with the figures, word for word and marked as DfT's: ones about a day
  shown are always in view, and ones about a whole table open with a click. They say when
  a change is a correction to the data rather than new or removed chargers.
- Only differences and shares are worked out here, and the page says which.
- Text from the tables is escaped, and the page has no scripts and no cookies.
"""

from collections.abc import Iterable, Sequence
from datetime import date
from itertools import pairwise
from pathlib import Path

from pipeline import dft, documents, seo
from pipeline.dft import CHARGERS, PER_100K, RAPID_CHARGERS, UK, Statistics, Table
from pipeline.transparency import _e, _link

FOLDER = "uk-charging-in-numbers"
# The tables this page shows. DfT's count by council area is for pipeline/council_areas.py.
TABLES = ("monthly", "speeds", "places", "roads", "vehicles")
TITLE = "UK public EV charging in numbers"
FAQ_URL = (
    "https://www.gov.uk/government/publications/"
    "electric-vehicle-charging-device-statistics-information/"
    "electric-vehicle-charging-infrastructure-statistics-frequently-asked-questions"
)
METHOD_URL = (
    "https://www.gov.uk/government/publications/"
    "electric-vehicle-charging-device-statistics-information/"
    "electric-vehicle-public-charging-infrastructure-statistics-methodology-note"
)
COLLECTION_URL = (
    "https://www.gov.uk/government/collections/electric-vehicle-charging-infrastructure-statistics"
)
STATUS_URL = (
    "https://osr.statisticsauthority.gov.uk/policies/official-statistics-policies/"
    "official-statistics-in-development/"
)
# The power each of DfT's names covers (its note 2 on table EVCI0201).
POWER = {
    "Standard": "3 kW to under 8 kW",
    "Standard plus": "8 kW to under 50 kW",
    "Rapid": "50 kW to under 150 kW",
    "Ultra-rapid": "150 kW or more",
}
ENGLISH_REGIONS = frozenset(dft.AREAS[2:11])
TICK_STEPS = (10_000, 20_000, 25_000, 50_000, 100_000, 200_000, 250_000)

STYLE = """
<style>
:root { --all: #257de0; --rapid: #f47230; }
@media (prefers-color-scheme: dark) { :root { --all: #338ced; --rapid: #e76624; } }
td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; }
td.n { white-space: nowrap; }
.lead { font-size: 1.1rem; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr)); gap: 1rem;
  padding: 0; margin: 1.5rem 0; list-style: none; }
.tiles li { border: 1px solid var(--line); border-radius: 0.5rem; padding: 0.75rem 1rem; }
.tiles strong { display: block; font-size: 1.9rem; line-height: 1.2; font-weight: 600; }
.tiles small { display: block; color: var(--muted); font-size: 0.875rem; }
figure { margin: 1rem 0; }
figcaption { font-weight: 600; margin-bottom: 0.75rem; }
.chart { position: relative; height: 17rem; margin: 0 0.5rem 2rem 4rem; }
.chart svg { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
.chart line { stroke: var(--line); stroke-width: 1; vector-effect: non-scaling-stroke; }
.chart polyline { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round;
  vector-effect: non-scaling-stroke; }
.chart span { position: absolute; font-size: 0.8125rem; line-height: 1.2; white-space: nowrap; }
.chart .y { right: 100%; margin-right: 0.5rem; transform: translateY(-50%); color: var(--muted); }
.chart .x { top: 100%; margin-top: 0.5rem; color: var(--muted); transform: translateX(-50%); }
.chart .dot { width: 8px; height: 8px; border-radius: 50%; border: 2px solid var(--bg);
  transform: translate(-50%, -50%); box-sizing: content-box; }
.chart .end { right: 0; transform: translateY(-100%); margin-top: -0.6rem; }
.key { display: inline-block; width: 0.75rem; height: 0.75rem; border-radius: 3px;
  margin-right: 0.35rem; vertical-align: -0.05rem; }
.chart .month { top: 0; bottom: 0; }
.chart .month:hover { background: linear-gradient(var(--muted), var(--muted)) center / 1px 100%
  no-repeat; }
.chart .month b { display: none; position: absolute; top: 0; z-index: 1; padding: 0.4rem 0.6rem;
  border: 1px solid var(--line); border-radius: 0.35rem; background: var(--bg); color: var(--fg);
  font-weight: 400; line-height: 1.5; pointer-events: none; }
.chart .month:hover b { display: block; }
.chart .early b { left: calc(50% + 0.5rem); }
.chart .late b { right: calc(50% + 0.5rem); }
td .bar { display: block; height: 0.75rem; min-width: 1px; border-radius: 0 4px 4px 0;
  background: var(--all); }
td.wide { width: 35%; min-width: 6rem; vertical-align: middle; }
td.part { padding-left: 1.5rem; }
.said { color: var(--muted); font-size: 0.95rem; }
.said li { margin-bottom: 0.4rem; }
details { margin: 0 0 1rem; }
summary { cursor: pointer; color: var(--link); }
details table { width: auto; }
@media (max-width: 40rem) { th, td { padding: 0.35rem; font-size: 0.875rem; }
  td.part { padding-left: 0.9rem; } td.wide, .chart .x.between { display: none; } }
</style>
"""


def _day(day: date) -> str:
    # A space that keeps the parts of a date on one line.
    return f"{day.day}&nbsp;{day:%B}&nbsp;{day.year}"


def _n(value: float | None) -> str:
    """A figure as DfT gives it: whole, or to the tenth it publishes."""
    if value is None:
        return "not available"
    return f"{value:,.0f}" if value == int(value) else f"{value:,.1f}"


def _table(caption: str, heads: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    """A table of cells that are HTML already. A cell that starts "<td" is used as it is;
    the first column is each row's name, and the rest are figures set to the right."""

    def cell(index: int, value: str) -> str:
        if value.startswith("<td"):
            return value
        return f"<td>{value}</td>" if index == 0 else f'<td class="n">{value}</td>'

    head = "".join(
        f'<th scope="col"{" class=n" if index else ""}>{text}</th>'
        if text
        else '<td class="wide" aria-hidden="true"></td>'
        for index, text in enumerate(heads)
    )
    body = "".join(
        f"<tr>{''.join(cell(i, value) for i, value in enumerate(row))}</tr>\n" for row in rows
    )
    return (
        f'<div class="table-wrap"><table><caption>{caption}</caption>'
        f"<thead><tr>{head}</tr></thead>\n<tbody>{body}</tbody></table></div>"
    )


def _bar(value: float, largest: float) -> str:
    width = 100 * value / largest if largest else 0
    return (
        '<td class="wide" aria-hidden="true">'
        f'<span class="bar" style="width:{width:.1f}%"></span></td>'
    )


def _notes(table: Table, days: Iterable[date]) -> str:
    """DfT's notes: on these days' figures in view, on the whole table behind a click."""
    said = "".join(
        f"<li>{_day(day)}: &ldquo;{_e(text)}&rdquo;</li>" for day, text in table.notes_on(days)
    )
    general = "".join(f"<li>&ldquo;{_e(table.notes[n])}&rdquo;</li>" for n in table.table_notes)
    return (
        f'<p class="said">DfT&rsquo;s own notes on these dates:</p><ul class="said">{said}</ul>'
        if said
        else ""
    ) + (
        f"<details><summary>DfT&rsquo;s notes on the whole table</summary>"
        f'<ul class="said">{general}</ul></details>'
        if general
        else ""
    )


def _year_before(day: date) -> date:
    """The same day a year earlier. DfT's figures are for the first of a month."""
    return date(day.year - 1, day.month, min(day.day, 28))


def _headline(statistics: Statistics) -> str:
    """How many chargers there are, and how many more or fewer than a year before."""
    monthly = statistics.monthly
    newest = monthly.newest
    total = monthly.on(newest)[UK, CHARGERS]
    text = (
        "By the Department for Transport&rsquo;s (DfT&rsquo;s) count, the UK had "
        f"{_n(total)} public EV chargers on {_day(newest)}"
    )
    before = monthly.on(_year_before(newest)).get((UK, CHARGERS))
    if not total or not before:
        return f"{text}."
    change = total - before
    return (
        f"{text}, {_n(abs(change))} {'more' if change >= 0 else 'fewer'} than a year before "
        f"({'up' if change >= 0 else 'down'} {abs(change) / before:.1%})."
    )


def _last_year(monthly: Table) -> list[date]:
    return [day for day in monthly.dates if day >= _year_before(monthly.newest)]


def _corrections(monthly: Table) -> str:
    """Where to read about corrections, which can be part of the change over a year."""
    if not monthly.notes_on(_last_year(monthly)):
        return ""
    return (
        " Part of a change like this can be corrections to the data rather than new or removed "
        'chargers: see <a href="#corrections">DfT&rsquo;s notes</a>.'
    )


def _complete_vehicles(table: Table) -> list[tuple[date, dict]]:
    """The dates with vehicle numbers, which DfT adds a quarter after the chargers."""
    found = [(day, table.on(day)) for day in table.dates]
    return [(day, row) for day, row in found if row.get(("BEVs per public EV charger",))]


def _tiles(statistics: Statistics) -> str:
    monthly, roads = statistics.monthly, statistics.roads
    now = monthly.on(monthly.newest)
    tiles = [
        (_n(now[UK, CHARGERS]), "public chargers in the UK", monthly.newest),
        (_n(now[UK, RAPID_CHARGERS]), "of them charge at 50 kW or more", monthly.newest),
        (
            _n(roads.on(roads.newest)[("Total rapid and ultra-rapid",)]),
            "chargers of 50 kW or more within a mile of England&rsquo;s main roads",
            roads.newest,
        ),
    ]
    if vehicles := _complete_vehicles(statistics.vehicles):
        day, row = vehicles[-1]
        tiles.append(
            (
                _n(row[("BEVs per public EV charger",)]),
                "battery electric vehicles for each public charger",
                day,
            )
        )
    items = "".join(
        f"<li><strong>{value}</strong>{label}<small>{_day(day)}</small></li>"
        for value, label, day in tiles
    )
    return f'<ul class="tiles">{items}</ul>'


def _scale(largest: float) -> list[int]:
    """Round numbers for the side of a chart, with room for a label above the last point."""
    for step in TICK_STEPS:
        top = step * -(-int(largest / 0.87) // step)
        if top // step <= 5:
            break
    return list(range(0, top + 1, step))


def _chart(monthly: Table) -> str:
    """Chargers each month as two lines, with a label for each month on hover."""
    days = monthly.dates
    figures = {day: monthly.on(day) for day in days}
    lines = {
        key: [(day, figures[day][UK, key]) for day in days if figures[day].get((UK, key))]
        for key in (CHARGERS, RAPID_CHARGERS)
    }
    ticks = _scale(max(value for line in lines.values() for _, value in line))
    span = max((days[-1] - days[0]).days, 1)

    def x(day: date) -> float:
        return 100 * (day - days[0]).days / span

    def y(value: float) -> float:
        return 100 - 100 * value / ticks[-1]

    grid = "".join(f'<line x1="0" x2="100" y1="{y(t):.2f}" y2="{y(t):.2f}"/>' for t in ticks)
    parts = [f'<span class="y" style="top:{y(t):.2f}%">{t:,}</span>' for t in ticks]
    months = (1,) if len(days) > 36 else (1, 4, 7, 10)
    parts += [
        f'<span class="x{"" if day.month in (1, 7) else " between"}" style="left:{x(day):.2f}%">'
        f"{f'Jan {day.year}' if day.month == 1 else f'{day:%b}'}</span>"
        for day in days
        if day.month in months
    ]
    drawn = ""
    for key, colour, name in (
        (CHARGERS, "--all", "All chargers"),
        (RAPID_CHARGERS, "--rapid", "50 kW or more"),
    ):
        points = " ".join(f"{x(day):.2f},{y(value):.2f}" for day, value in lines[key])
        drawn += f'<polyline points="{points}" style="stroke:var({colour})"/>'
        last, value = lines[key][-1]
        parts.append(
            f'<span class="dot" style="left:{x(last):.2f}%;top:{y(value):.2f}%;'
            f'background:var({colour})"></span>'
            f'<span class="end" style="top:{y(value):.2f}%">'
            f'<i class="key" style="background:var({colour})"></i>{name}: {_n(value)}</span>'
        )
    # Each month's label shows while the pointer is nearer to it than to the next one.
    middles = [0.0, *((x(a) + x(b)) / 2 for a, b in pairwise(days)), 100.0]
    for day, start, end in zip(days, middles, middles[1:], strict=False):
        side = "early" if x(day) < 50 else "late"
        parts.append(
            f'<span class="month {side}" style="left:{start:.2f}%;width:{end - start:.2f}%">'
            f"<b>{_day(day)}<br>All chargers: {_n(figures[day].get((UK, CHARGERS)))}<br>"
            f"50 kW or more: {_n(figures[day].get((UK, RAPID_CHARGERS)))}</b></span>"
        )
    rows = [
        (
            _day(day),
            _n(figures[day].get((UK, CHARGERS))),
            _n(figures[day].get((UK, RAPID_CHARGERS))),
        )
        for day in reversed(days)
    ]
    table = _table("Public EV chargers in the UK", ("Date", "All chargers", "50 kW or more"), rows)
    return (
        "<figure><figcaption>Public EV chargers in the UK at the start of each month</figcaption>"
        f'<div class="chart" aria-hidden="true"><svg viewBox="0 0 100 100" '
        f'preserveAspectRatio="none">{grid}{drawn}</svg>{"".join(parts)}</div>'
        f"<details><summary>Every month in a table</summary>{table}</details></figure>"
    )


def _growth(statistics: Statistics) -> str:
    monthly = statistics.monthly
    return (
        "<h2>Month by month</h2>"
        "<p>Each figure is the number of chargers reported as working on the first of the month, "
        "so a rise is new chargers less the ones taken away. Some changes are corrections to the "
        "data instead, and DfT&rsquo;s notes below the chart say where it knows of one.</p>"
        f'{_chart(monthly)}<div id="corrections">{_notes(monthly, _last_year(monthly))}</div>'
    )


def _areas(monthly: Table) -> str:
    now = monthly.on(monthly.newest)
    rows = [
        (
            f'<td class="part">{_e(area)}</td>' if area in ENGLISH_REGIONS else _e(area),
            _n(now[area, CHARGERS]),
            _n(now[area, PER_100K]),
            _n(now[area, RAPID_CHARGERS]),
        )
        for area in dft.AREAS
    ]
    return "<h2>By country and region</h2>" + _table(
        f"Public chargers on {_day(monthly.newest)}",
        ("Area", "Chargers", "For every 100,000 people", "50 kW or more"),
        rows,
    )


def _speeds(speeds: Table) -> str:
    now = speeds.on(speeds.newest)
    total = sum(now[(speed,)] or 0 for speed in dft.SPEEDS)
    largest = max(now[(speed,)] or 0 for speed in dft.SPEEDS)
    rows = [
        (
            f"{speed}<br><small>{POWER[speed]}</small>",
            _n(now[(speed,)]),
            f"{(now[(speed,)] or 0) / total:.0%}" if total else "",
            _bar(now[(speed,)] or 0, largest),
        )
        for speed in dft.SPEEDS
    ]
    return (
        "<h2>By speed</h2>"
        "<p>These are DfT&rsquo;s names. A charger counts at the most power its fastest connector "
        "can give, and a car may draw less. DfT "
        f"{_link(FAQ_URL, 'stopped using the names slow and fast')} for its statistics in 2026.</p>"
        + _table(
            f"Public chargers in the UK by power on {_day(speeds.newest)}",
            ("Speed", "Chargers", "Share", ""),
            rows,
        )
        + _notes(speeds, [speeds.newest])
    )


def _places(places: Table) -> str:
    now = places.on(places.newest)
    names = sorted({of[0] for of in now}, key=lambda name: (-(now[name, CHARGERS] or 0), name))
    largest = max(now[name, CHARGERS] or 0 for name in names)
    rows = [
        (
            _e(name.capitalize()),
            _n(now[name, CHARGERS]),
            _n(now.get((name, RAPID_CHARGERS))),
            _bar(now[name, CHARGERS] or 0, largest),
        )
        for name in names
    ]
    return (
        "<h2>By kind of place</h2>"
        + _table(
            f"Public chargers in the UK by kind of place on {_day(places.newest)}",
            ("Place", "Chargers", "50 kW or more", ""),
            rows,
        )
        + _notes(places, [places.newest])
    )


def _roads(roads: Table) -> str:
    keys = ("Rapid", "Ultra-rapid", "Total rapid and ultra-rapid")
    everyone = ("Total rapid and ultra-rapid open-access",)
    now = roads.on(roads.newest)
    rows = [
        (_day(day), *(_n(roads.on(day).get(key)) for key in (*((k,) for k in keys), everyone)))
        for day in reversed(roads.dates)
    ]
    return (
        "<h2>Near England&rsquo;s main roads</h2>"
        "<p>DfT counts chargers of 50 kW or more within a mile of England&rsquo;s strategic road "
        "network: the motorways and major A roads. The mile is measured along the road from each "
        f"junction. On {_day(roads.newest)} there were {_n(now[(keys[2],)])}, and "
        f"{_n(now[everyone])} of them were not limited to one make of vehicle.</p>"
        + _table(
            "Chargers of 50 kW or more within a mile of England&rsquo;s main roads",
            ("Date", "Rapid", "Ultra-rapid", "Both", "Both, for any make"),
            rows,
        )
        + _notes(roads, roads.dates)
    )


def _vehicles(vehicles: Table) -> str:
    found = _complete_vehicles(vehicles)
    if not found:
        return ""
    (first, before), (last, now) = found[0], found[-1]
    ratio = ("BEVs per public EV charger",)
    waiting = [day for day in vehicles.dates if day > last]
    rows = [
        (
            _day(day),
            _n(row[("Number of BEVs",)]),
            _n(row[ratio]),
            _n(row[("PiVs per public EV charger",)]),
        )
        for day, row in reversed(found)
    ]
    return (
        "<h2>Electric vehicles for each charger</h2>"
        f"<p>On {_day(last)} the UK had {_n(now[ratio])} licensed battery electric vehicles for "
        f"each public charger. On {_day(first)} it had {_n(before[ratio])}. This does not show how "
        "busy public chargers are, because it does not say how many drivers charge at home or at "
        "work.</p>"
        + _table(
            "Licensed vehicles for each public charger in the UK",
            (
                "Date",
                "Battery electric vehicles",
                "For each charger",
                "All plug-in vehicles, for each charger",
            ),
            rows,
        )
        + (
            f"<p>DfT had not yet added vehicle numbers for {_day(waiting[-1])}.</p>"
            if waiting
            else ""
        )
        + _notes(vehicles, [day for day, _ in found])
    )


def _sources(statistics: Statistics) -> str:
    items = []
    for name in TABLES:
        table: Table = getattr(statistics, name)
        planned = f", next one planned for {_e(table.next_update)}" if table.next_update else ""
        items.append(
            f"<li>{_link(table.page_url, table.title)} "
            f"({_link(table.file_url, 'spreadsheet')}). Published {_day(table.published)}"
            f"{planned}. Sources DfT names: {_e('; '.join(table.sources))}.</li>"
        )
    return (
        "<h2>Sources and credit</h2>"
        "<p>Source: Department for Transport. Contains public sector information licensed "
        f"under the {_link(statistics.licence_url, statistics.licence)}. DfT names Zapmap as the "
        "source of every charger figure. Neither has checked or endorses this page. "
        f"DfT&rsquo;s {_link(COLLECTION_URL, 'own reports')} say more about what the figures "
        f"show.</p><ul>{''.join(items)}</ul>"
    )


def render(statistics: Statistics) -> str:
    """The whole page."""
    monthly = statistics.monthly
    body = f"""{STYLE}
<p class="lead">{_headline(statistics)}{_corrections(statistics.monthly)}</p>
<p class="note"><strong>These are DfT&rsquo;s figures, not this map&rsquo;s.</strong> DfT takes
them from Zapmap, which collects them from the main charging networks, and estimates that they
cover over 95% of the network. The <a href="../">map</a> on this site is separate. It shows
chargers from the operators&rsquo; own open data, and not every operator is on it, so its count is
different.</p>
{_tiles(statistics)}
{_growth(statistics)}
{_areas(monthly)}
{_speeds(statistics.speeds)}
{_places(statistics.places)}
{_roads(statistics.roads)}
{_vehicles(statistics.vehicles)}
<h2>Before you use these figures</h2>
<ul>
<li>A charger here is the part of a unit that charges one vehicle at a time. A unit that can charge
two cars at once is two chargers.</li>
<li>DfT calls them {_link(STATUS_URL, "official statistics in development")}: they are still being
tested and improved, and are its best estimate rather than an exact count.</li>
<li>New and removed chargers may not show until a later month.</li>
<li>Chargers at homes and workplaces that the public cannot use are not counted.</li>
<li>The monthly and quarterly tables have different dates, so do not add them together or take one
from another.</li>
</ul>
<p>DfT says more in its {_link(FAQ_URL, "questions and answers")} and its
{_link(METHOD_URL, "note on methods")}.</p>
{_sources(statistics)}
<h2>How this page is made</h2>
<p>A program looks for newer tables on GOV.UK once a day and rebuilds this page from them. It last
did so on {_day(statistics.checked_at.date())}. The figures and the notes in quotation marks are
DfT&rsquo;s. Only the change over a year and the shares by speed are worked out here. The program
and the words around the figures were written with an AI assistant&rsquo;s help, but no AI writes or
changes the figures.</p>"""
    total = _n(monthly.on(monthly.newest)[UK, CHARGERS])
    return documents.page(
        TITLE,
        body,
        path=f"{FOLDER}/",
        summary=seo.description(
            f"The UK had {total} public EV chargers on {_day(monthly.newest)}. Official figures "
            "by month, region, speed and kind of place, with their sources."
        ),
    )


def write(out: Path) -> Path:
    """Write the page from the newest copy of DfT's tables: the build's own or the committed one."""
    path = out / FOLDER / "index.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(dft.newest_copy(out / dft.FILE)), encoding="utf-8")
    return path

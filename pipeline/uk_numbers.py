"""The "UK public EV charging in numbers" page, from DfT's statistics (ADR 0045).

    uv run python -m pipeline.build_site --out build    # writes this page too

uk-charging-in-numbers/ shows the Department for Transport's official figures: how many
public chargers the UK has and had each month, by country and region, speed, kind of
place, near England's main roads, and electric vehicles per charger. pipeline/dft.py
reads the figures; the site build writes the page from the newest copy, so it changes by
itself after DfT publishes.

Rules:
- The figures are DfT's, not this map's, and the page says so first. None of them is added
  to or mixed with the operator data on the map. pipeline/our_numbers.py sets the two beside
  each other, on a page of its own.
- DfT's notes come with the figures, word for word and marked as DfT's: ones about a day
  shown are always in view, and ones about a whole table open with a click. They say when
  a change is a correction to the data rather than new or removed chargers.
- Only differences and shares are worked out here, and the page says which.
- Text from the tables is escaped, and the page has no scripts and no cookies.
"""

from collections.abc import Iterable
from datetime import date
from pathlib import Path

from pipeline import dft, documents, seo
from pipeline.charts import BLUE, ORANGE, STYLE, Line, bar, day_words, line_chart, number, table
from pipeline.dft import CHARGERS, PER_100K, RAPID_CHARGERS, UK, Statistics, Table
from pipeline.transparency import _e, _link

FOLDER = "uk-charging-in-numbers"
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


def notes(table: Table, days: Iterable[date], *, whole: bool = True) -> str:
    """DfT's notes: on these days' figures in view, on the whole table behind a click."""
    said = "".join(
        f"<li>{day_words(day)}: &ldquo;{_e(text)}&rdquo;</li>" for day, text in table.notes_on(days)
    )
    general = "".join(f"<li>&ldquo;{_e(table.notes[n])}&rdquo;</li>" for n in table.table_notes)
    return (
        f'<p class="said">DfT&rsquo;s own notes on these dates:</p><ul class="said">{said}</ul>'
        if said
        else ""
    ) + (
        f"<details><summary>DfT&rsquo;s notes on the whole table</summary>"
        f'<ul class="said">{general}</ul></details>'
        if general and whole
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
        f"{number(total)} public EV chargers on {day_words(newest)}"
    )
    before = monthly.on(_year_before(newest)).get((UK, CHARGERS))
    if not total or not before:
        return f"{text}."
    change = total - before
    return (
        f"{text}, {number(abs(change))} {'more' if change >= 0 else 'fewer'} than a year before "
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
        (number(now[UK, CHARGERS]), "public chargers in the UK", monthly.newest),
        (number(now[UK, RAPID_CHARGERS]), "of them charge at 50 kW or more", monthly.newest),
        (
            number(roads.on(roads.newest)[("Total rapid and ultra-rapid",)]),
            "chargers of 50 kW or more within a mile of England&rsquo;s main roads",
            roads.newest,
        ),
    ]
    if vehicles := _complete_vehicles(statistics.vehicles):
        day, row = vehicles[-1]
        tiles.append(
            (
                number(row[("BEVs per public EV charger",)]),
                "battery electric vehicles for each public charger",
                day,
            )
        )
    items = "".join(
        f"<li><strong>{value}</strong>{label}<small>{day_words(day)}</small></li>"
        for value, label, day in tiles
    )
    return f'<ul class="tiles">{items}</ul>'


def _chart(monthly: Table) -> str:
    def figures(key: str) -> dict[date, float]:
        found = {day: monthly.on(day).get((UK, key)) for day in monthly.dates}
        return {day: value for day, value in found.items() if value is not None}

    return line_chart(
        "Public EV chargers in the UK at the start of each month",
        (
            Line("All chargers", BLUE, figures(CHARGERS)),
            Line("50 kW or more", ORANGE, figures(RAPID_CHARGERS)),
        ),
    )


def _growth(statistics: Statistics) -> str:
    monthly = statistics.monthly
    return (
        "<h2>Month by month</h2>"
        "<p>Each figure is the number of chargers reported as working on the first of the month, "
        "so a rise is new chargers less the ones taken away. Some changes are corrections to the "
        "data instead, and DfT&rsquo;s notes below the chart say where it knows of one.</p>"
        f'{_chart(monthly)}<div id="corrections">{notes(monthly, _last_year(monthly))}</div>'
    )


def _areas(monthly: Table) -> str:
    now = monthly.on(monthly.newest)
    rows = [
        (
            f'<td class="part">{_e(area)}</td>' if area in ENGLISH_REGIONS else _e(area),
            number(now[area, CHARGERS]),
            number(now[area, PER_100K]),
            number(now[area, RAPID_CHARGERS]),
        )
        for area in dft.AREAS
    ]
    return "<h2>By country and region</h2>" + table(
        f"Public chargers on {day_words(monthly.newest)}",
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
            number(now[(speed,)]),
            f"{(now[(speed,)] or 0) / total:.0%}" if total else "",
            bar(now[(speed,)] or 0, largest),
        )
        for speed in dft.SPEEDS
    ]
    return (
        "<h2>By speed</h2>"
        "<p>These are DfT&rsquo;s names. A charger counts at the most power its fastest connector "
        "can give, and a car may draw less. DfT "
        f"{_link(FAQ_URL, 'stopped using the names slow and fast')} for its statistics in 2026.</p>"
        + table(
            f"Public chargers in the UK by power on {day_words(speeds.newest)}",
            ("Speed", "Chargers", "Share", ""),
            rows,
        )
        + notes(speeds, [speeds.newest])
    )


def _places(places: Table) -> str:
    now = places.on(places.newest)
    names = sorted({of[0] for of in now}, key=lambda name: (-(now[name, CHARGERS] or 0), name))
    largest = max(now[name, CHARGERS] or 0 for name in names)
    rows = [
        (
            _e(name.capitalize()),
            number(now[name, CHARGERS]),
            number(now.get((name, RAPID_CHARGERS))),
            bar(now[name, CHARGERS] or 0, largest),
        )
        for name in names
    ]
    return (
        "<h2>By kind of place</h2>"
        + table(
            f"Public chargers in the UK by kind of place on {day_words(places.newest)}",
            ("Place", "Chargers", "50 kW or more", ""),
            rows,
        )
        + notes(places, [places.newest])
    )


def _roads(roads: Table) -> str:
    keys = ("Rapid", "Ultra-rapid", "Total rapid and ultra-rapid")
    everyone = ("Total rapid and ultra-rapid open-access",)
    now = roads.on(roads.newest)
    rows = [
        (
            day_words(day),
            *(number(roads.on(day).get(key)) for key in (*((k,) for k in keys), everyone)),
        )
        for day in reversed(roads.dates)
    ]
    return (
        "<h2>Near England&rsquo;s main roads</h2>"
        "<p>DfT counts chargers of 50 kW or more within a mile of England&rsquo;s strategic road "
        "network: the motorways and major A roads. The mile is measured along the road from each "
        f"junction. On {day_words(roads.newest)} there were {number(now[(keys[2],)])}, and "
        f"{number(now[everyone])} of them were not limited to one make of vehicle.</p>"
        + table(
            "Chargers of 50 kW or more within a mile of England&rsquo;s main roads",
            ("Date", "Rapid", "Ultra-rapid", "Both", "Both, for any make"),
            rows,
        )
        + notes(roads, roads.dates)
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
            day_words(day),
            number(row[("Number of BEVs",)]),
            number(row[ratio]),
            number(row[("PiVs per public EV charger",)]),
        )
        for day, row in reversed(found)
    ]
    return (
        "<h2>Electric vehicles for each charger</h2>"
        f"<p>On {day_words(last)} the UK had {number(now[ratio])} licensed battery electric "
        f"vehicles for each public charger. On {day_words(first)} it had "
        f"{number(before[ratio])}. This does not show how "
        "busy public chargers are, because it does not say how many drivers charge at home or at "
        "work.</p>"
        + table(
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
            f"<p>DfT had not yet added vehicle numbers for {day_words(waiting[-1])}.</p>"
            if waiting
            else ""
        )
        + notes(vehicles, [day for day, _ in found])
    )


def _sources(statistics: Statistics) -> str:
    items = []
    for name in dft.SPECS:
        table: Table = getattr(statistics, name)
        planned = f", next one planned for {_e(table.next_update)}" if table.next_update else ""
        items.append(
            f"<li>{_link(table.page_url, table.title)} "
            f"({_link(table.file_url, 'spreadsheet')}). Published {day_words(table.published)}"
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
different. <a href="../map-in-numbers/#beside-dft">See the two counts side by side</a>.</p>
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
did so on {day_words(statistics.checked_at.date())}. The figures and the notes in quotation marks
are DfT&rsquo;s. Only the change over a year and the shares by speed are worked out here. The
program and the words around the figures were written with an AI assistant&rsquo;s help, but no AI
writes or changes the figures.</p>"""
    total = number(monthly.on(monthly.newest)[UK, CHARGERS])
    return documents.page(
        TITLE,
        body,
        path=f"{FOLDER}/",
        summary=seo.description(
            f"The UK had {total} public EV chargers on {day_words(monthly.newest)}. Official "
            "figures by month, region, speed and kind of place, with their sources."
        ),
    )


def write(out: Path) -> Path:
    """Write the page from the newest copy of DfT's tables: the build's own or the committed one."""
    path = out / FOLDER / "index.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(dft.newest_copy(out / dft.FILE)), encoding="utf-8")
    return path

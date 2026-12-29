"""The "This map in numbers" page: our own statistics, and DfT's beside them (ADR 0046).

    uv run python -m pipeline.build_site --out build    # writes this page too

map-in-numbers/ shows how many chargers this map holds and has held each day, by speed and
network, from the record pipeline/our_statistics.py keeps. Its last part puts the totals
beside the Department for Transport's (pipeline/dft.py), date by date.

Rules:
- The page says first that this is a count of the map, not of the UK. Most changes in it
  come from the data, such as a network being added, so each large one is listed.
- The two sources are set side by side, never added together or mixed. Each figure keeps its
  own date, and DfT's notes on the dates shown are quoted with it.
- The page says why the counts differ, and never that either is wrong, or whose chargers are
  missing from it.
- Text from feeds and tables is escaped, and the page has no scripts and no cookies.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pipeline import dft, documents, our_statistics, seo
from pipeline.charts import (
    BLUE,
    ORANGE,
    STYLE,
    Line,
    bar,
    day_words,
    line_chart,
    number,
    table,
    thinned,
)
from pipeline.dft import CHARGERS, RAPID_CHARGERS, Statistics, Table
from pipeline.dft import UK as WHOLE_UK
from pipeline.our_statistics import SPEEDS, Day, OurStatistics, SpeedName
from pipeline.transparency import _e
from pipeline.uk_numbers import POWER, notes

FOLDER = "map-in-numbers"
TITLE = "This map in numbers"
RAPID: tuple[SpeedName, ...] = ("rapid", "ultra_rapid")
# A day of this map's is set beside a DfT date only this many days or fewer from it.
NEAR_DAYS = 3
# A network's change from one day to the next is listed from this many chargers.
LARGE_CHANGE = 500
CHANGES_IN_VIEW = 12
# What happened on some of the days listed, checked by hand, by date and network id.
KNOWN_CHANGES = {
    (date(2026, 12, 2), "chargeplace_scotland"): (
        "Older records of EZO&rsquo;s sites were taken out when EZO&rsquo;s own data was added"
    ),
    (date(2026, 12, 23), "ubitricity"): (
        "Its sites moved into Shell Recharge&rsquo;s data and were off this map for a day "
        '(<a href="../findings/ubitricity-moved-to-shell-recharge/">what happened</a>)'
    ),
    (date(2026, 12, 24), "shell_recharge"): "ubitricity&rsquo;s sites are in its data from here on",
}


@dataclass(frozen=True)
class Pair:
    """A date of DfT's and the day of ours nearest to it."""

    theirs: date
    ours: Day


def nearest(ours: OurStatistics, day: date) -> Day | None:
    found = min(ours.days, key=lambda kept: (abs((kept.date - day).days), kept.date))
    return found if abs((found.date - day).days) <= NEAR_DAYS else None


def pairs(ours: OurStatistics, theirs: Table) -> list[Pair]:
    """DfT's dates that this map has a record for, oldest first."""
    found = ((day, nearest(ours, day)) for day in theirs.dates)
    return [Pair(day, kept) for day, kept in found if kept]


def _total(day: Day, name: SpeedName) -> int:
    return day.total([name])


def _tiles(day: Day) -> str:
    networks = day.networks.values()
    tiles = (
        (day.total(), "chargers on this map"),
        (day.total(RAPID), "of them charge at 50 kW or more"),
        (sum(network.sites for network in networks), "locations"),
        (len(day.networks), "networks"),
    )
    items = "".join(
        f"<li><strong>{number(value)}</strong>{label}<small>{day_words(day.date)}</small></li>"
        for value, label in tiles
    )
    return f'<ul class="tiles">{items}</ul>'


def _changes(ours: OurStatistics) -> list[tuple[str, str, str]]:
    """Networks added, no longer listed, or much changed from one record to the next, newest
    first: the date, the network and what changed."""
    found, seen = [], set()
    for before, now in zip(ours.days, ours.days[1:], strict=False):
        for network in sorted(before.networks.keys() | now.networks.keys()):
            old, new = before.networks.get(network), now.networks.get(network)
            if old:
                seen.add(network)
            if old and new and abs(new.chargers - old.chargers) < LARGE_CHANGE:
                continue
            if new is None:
                said = f"Not on the map; it had {number(old.chargers)} chargers the day before"
            elif old is None:
                added = "Back" if network in seen else "Added"
                said = f"{added}, with {number(new.chargers)} chargers"
            else:
                said = f"From {number(old.chargers)} to {number(new.chargers)} chargers"
            if known := KNOWN_CHANGES.get((now.date, network)):
                said += f". {known}"
            found.append((day_words(now.date), _e(ours.names.get(network, network)), f"{said}."))
    return found[::-1]


def _growth(ours: OurStatistics) -> str:
    days = thinned([day.date for day in ours.days])
    shown = [day for day in ours.days if day.date in days]
    chart = line_chart(
        "Chargers on this map",
        (
            Line("All chargers", BLUE, {day.date: day.total() for day in shown}),
            Line("50 kW or more", ORANGE, {day.date: day.total(RAPID) for day in shown}),
        ),
    )
    changes = _changes(ours)

    def listed(caption: str, rows: Sequence[tuple[str, str, str]]) -> str:
        cells = [
            (f"{name}<br><small>{day}</small>", f"<td>{said}</td>") for day, name, said in rows
        ]
        return table(caption, ("Network and date", "Change"), cells, words=True)

    return (
        "<h2>Day by day</h2>"
        "<p>This is not how fast the UK is getting new chargers. Most of the large steps are "
        "networks whose data was added to this map, not chargers that had just opened.</p>"
        f"{chart}"
        + (
            "<h3>What the large steps were</h3>"
            "<p>These are the days a network was added or left, or its count changed by "
            f"{number(LARGE_CHANGE)} or more. A count can change because data was corrected or "
            "moved, as well as when chargers open or close.</p>"
            + listed("Large changes in this map&rsquo;s count", changes[:CHANGES_IN_VIEW])
            if changes
            else ""
        )
        + (
            "<details><summary>Earlier changes</summary>"
            + listed("Earlier large changes", changes[CHANGES_IN_VIEW:])
            + "</details>"
            if changes[CHANGES_IN_VIEW:]
            else ""
        )
    )


def _speeds(day: Day) -> str:
    total = day.total()
    largest = max(_total(day, name) for name in SPEEDS)
    rows = [
        (
            f"{speed.name}<br><small>{POWER[speed.name]}</small>",
            number(_total(day, name)),
            f"{_total(day, name) / total:.0%}" if total else "",
            bar(_total(day, name), largest),
        )
        for name, speed in SPEEDS.items()
    ]
    unknown = _total(day, "unknown")
    return (
        "<h2>By speed</h2>"
        + table(
            f"Chargers on this map by power on {day_words(day.date)}",
            ("Speed", "Chargers", "Share", ""),
            rows,
        )
        + "<p>A charger counts at the most power its fastest connector can give. Standard includes "
        "a few whose data says less than 3 kW."
        + (f" The power of {number(unknown)} is not known." if unknown else "")
        + "</p>"
    )


def _networks(ours: OurStatistics, day: Day) -> str:
    def name(network: str) -> str:
        return _e(ours.names.get(network, network))

    order = sorted(day.networks, key=lambda network: (-day.networks[network].chargers, network))
    rows = [
        (
            name(network),
            number(found.sites),
            number(found.chargers),
            number(sum(found.speeds.get(speed, 0) for speed in RAPID)),
        )
        for network in order
        if (found := day.networks[network])
    ]
    copies = [name(i) for i in order if day.networks[i].sent_copy]
    kept = [name(i) for i in order if day.networks[i].kept_from_previous]
    return (
        "<h2>By network</h2>"
        "<p>A network here is one source of open data, under the name its data is published by. "
        "Some hold chargers of more than one brand.</p>"
        f"<details><summary>All {len(order)} networks</summary>"
        + table(
            f"Chargers on this map by network on {day_words(day.date)}",
            ("Network", "Locations", "Chargers", "50 kW or more"),
            rows,
        )
        + (f"<p>Counted from a copy the network sent: {', '.join(copies)}.</p>" if copies else "")
        + (
            f"<p>Not read that day, so counted from the last copy: {', '.join(kept)}.</p>"
            if kept
            else ""
        )
        + "</details>"
    )


def _beside(ours: OurStatistics, statistics: Statistics) -> str:
    """The two sources, date by date."""
    monthly, newest = statistics.monthly, ours.days[-1]
    official = {day: monthly.on(day) for day in monthly.dates}
    matched = pairs(ours, monthly)
    last = official[monthly.newest][WHOLE_UK, CHARGERS]
    chart = line_chart(
        "Public chargers in DfT&rsquo;s count and chargers on this map",
        (
            Line(
                "DfT",
                BLUE,
                {d: v for d, row in official.items() if (v := row.get((WHOLE_UK, CHARGERS)))},
            ),
            Line(
                "This map",
                ORANGE,
                {pair.ours.date: pair.ours.total() for pair in matched}
                | {newest.date: newest.total()},
            ),
        ),
    )
    rows = []
    for pair in reversed(matched):
        row = official[pair.theirs]
        kinds = (("All", CHARGERS, None), ("50 kW or more", RAPID_CHARGERS, RAPID))
        rows += (
            (
                day_words(pair.theirs)
                + (
                    f"<br><small>this map: {day_words(pair.ours.date)}</small>"
                    if pair.ours.date != pair.theirs
                    else ""
                ),
                f"<td>{kind}</td>",
                number(row.get((WHOLE_UK, key))),
                number(pair.ours.total(speeds)),
            )
            for kind, key, speeds in kinds
        )
    return (
        '<h2 id="beside-dft">Beside the official count</h2>'
        "<p>The Department for Transport (DfT) publishes the "
        '<a href="../uk-charging-in-numbers/">official count of public chargers</a>, taken from '
        f"Zapmap. Its newest figure is {number(last)} for {day_words(monthly.newest)}. This map "
        f"had {number(newest.total())} on {day_words(newest.date)}.</p>"
        f"{chart}"
        + (
            table(
                "The two counts on the same dates",
                ("Date", "Chargers", "DfT", "This map"),
                rows,
            )
            if rows
            else ""
        )
        + "<p>DfT&rsquo;s monthly figures are for the first of each month. This map&rsquo;s record "
        f"starts on {day_words(ours.days[0].date)}, so each new month adds to the table. A step in "
        "this map&rsquo;s line is often data being added: see the large steps above.</p>"
        + notes(monthly, [monthly.newest, *(pair.theirs for pair in matched)], whole=False)
        + _speeds_beside(ours, statistics.speeds)
        + """<h3>Why the counts differ</h3>
<ul>
<li><strong>This map does not have every network.</strong> DfT estimates that its source covers over
95% of the public network.</li>
<li><strong>The rules differ.</strong> DfT counts chargers reported as operational. This map leaves
out ones their operator marks as planned or removed, but keeps ones marked out of order. It also
counts a few hundred that are private or for taxis only, which the map hides unless asked.</li>
<li><strong>Changes reach each count at different times.</strong> This map reads operators&rsquo;
data once a day. DfT says new and removed chargers may not show in its figures until a later
month.</li>
<li><strong>Data gets corrected.</strong> Both counts can move without any charger opening or
closing.</li>
</ul>
<p>So the gap between them does not show that either count is wrong.
<a href="../findings/two-counts-compared/">We compared them by council area</a> in December
2026.</p>"""
    )


def _speeds_beside(ours: OurStatistics, speeds: Table) -> str:
    matched = pairs(ours, speeds)
    theirs, day = (
        (matched[-1].theirs, matched[-1].ours) if matched else (speeds.newest, ours.days[-1])
    )
    official = speeds.on(theirs)
    total = sum(official.get((name,)) or 0 for name in dft.SPEEDS)
    known = day.total(SPEEDS)
    if not total or not known:
        return ""
    rows = [
        (
            f"{speed.name}<br><small>{POWER[speed.name]}</small>",
            number(official.get((speed.name,))),
            f"{(official.get((speed.name,)) or 0) / total:.0%}",
            number(_total(day, name)),
            f"{_total(day, name) / known:.0%}",
        )
        for name, speed in SPEEDS.items()
    ]
    return (
        "<h3>By speed</h3>"
        "<p>DfT publishes speeds every three months. These are its figures for "
        f"{day_words(theirs)} and this map&rsquo;s for {day_words(day.date)}"
        + (
            ". The dates differ, so the shares compare better than the numbers"
            if theirs != day.date
            else ""
        )
        + ".</p>"
        + table(
            "The two counts by speed",
            ("Speed", "DfT", "Share", "This map", "Share"),
            rows,
        )
        + notes(speeds, [theirs], whole=False)
    )


def render(ours: OurStatistics, statistics: Statistics) -> str:
    """The whole page."""
    newest = ours.days[-1]
    total, networks = number(newest.total()), len(newest.networks)
    body = f"""{STYLE}
<p class="lead">On {day_words(newest.date)} this map held {total} EV chargers from {networks}
networks, and {number(newest.total(RAPID))} of them charge at 50 kW or more.</p>
<p class="note"><strong>This counts what is on this map, not every public charger in the
UK.</strong> The <a href="../">map</a> is a hobby project that reads operators&rsquo; own open data,
and it does not have every network. For the official count see
<a href="../uk-charging-in-numbers/">UK charging in numbers</a>.</p>
{_tiles(newest)}
{_growth(ours)}
{_speeds(newest)}
{_networks(ours, newest)}
{_beside(ours, statistics)}
<h2>How this page is made</h2>
<p>A program counts the map once a day, after it has read the operators&rsquo; data, and keeps each
day&rsquo;s count. The record starts on {day_words(ours.days[0].date)}. A charger is the part of a
unit that charges one vehicle at a time. Chargers their operator marks as planned or removed are
left out. The program and the words here were written with an AI assistant&rsquo;s help, but no AI
writes or changes the figures.</p>
<p>The charger data belongs to the operators, who are credited with their licences on
<a href="../data-licences/">data sources and licences</a>. DfT&rsquo;s figures: Department for
Transport, from Zapmap. Contains public sector information licensed under the
<a href="{_e(statistics.licence_url)}">{_e(statistics.licence)}</a>. None of them has checked or
endorses this page.</p>"""
    return documents.page(
        TITLE,
        body,
        path=f"{FOLDER}/",
        summary=seo.description(
            f"This map held {total} UK EV chargers from {networks} networks on "
            f"{day_words(newest.date)}. See each day&rsquo;s count, by speed and network, "
            "beside the official one."
        ),
    )


def write(out: Path) -> Path:
    """Write the page from the build's own files, or the committed copies."""
    ours = our_statistics.newest_copy(out / our_statistics.FILE)
    path = out / FOLDER / "index.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(ours, dft.newest_copy(out / dft.FILE)), encoding="utf-8")
    return path

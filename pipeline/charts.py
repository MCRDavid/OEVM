"""Tables and charts for the pages of numbers, as plain HTML and CSS with no scripts.

pipeline/uk_numbers.py (DfT's figures) and pipeline/our_numbers.py (this map's own) use
them, so the two pages look the same.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise

TICK_STEPS = (10_000, 20_000, 25_000, 50_000, 100_000, 200_000, 250_000)
# The page's two colours, set for light and dark in STYLE.
BLUE, ORANGE = "--all", "--rapid"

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


@dataclass(frozen=True)
class Line:
    name: str
    colour: str
    # A figure for each day that has one.
    figures: Mapping[date, float]


def day_words(day: date) -> str:
    # A space that keeps the parts of a date on one line.
    return f"{day.day}&nbsp;{day:%B}&nbsp;{day.year}"


def number(value: float | None) -> str:
    """A figure as DfT gives it: whole, or to the tenth it publishes."""
    if value is None:
        return "not available"
    return f"{value:,.0f}" if value == int(value) else f"{value:,.1f}"


def table(
    caption: str, heads: Sequence[str], rows: Iterable[Sequence[str]], *, words: bool = False
) -> str:
    """A table of cells that are HTML already. A cell that starts "<td" is used as it is;
    the first column is each row's name, and the rest are figures set to the right, unless
    the table is one of words."""

    def cell(index: int, value: str) -> str:
        if value.startswith("<td"):
            return value
        return f"<td>{value}</td>" if index == 0 else f'<td class="n">{value}</td>'

    head = "".join(
        f'<th scope="col"{" class=n" if index and not words else ""}>{text}</th>'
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


def bar(value: float, largest: float) -> str:
    width = 100 * value / largest if largest else 0
    return (
        '<td class="wide" aria-hidden="true">'
        f'<span class="bar" style="width:{width:.1f}%"></span></td>'
    )


def scale(largest: float) -> list[int]:
    """Round numbers for the side of a chart, with room for a label above the last point."""
    for step in TICK_STEPS:
        top = step * -(-int(largest / 0.87) // step)
        if top // step <= 5:
            break
    return list(range(0, top + 1, step))


def thinned(days: Sequence[date], most: int = 100) -> list[date]:
    """These days, or every so many of them back from the newest, so that a chart of years
    has no more points than its reader can tell apart."""
    step = -(-len(days) // most)
    return days[::-1][::step][::-1] if step else []


def _ticks_along(days: Sequence[date]) -> list[tuple[date, str, bool]]:
    """Where the dates go under a chart, as a day, its words and whether a phone has room."""
    span = (days[-1] - days[0]).days
    if span > 92:
        months = (1,) if span > 1096 else (1, 4, 7, 10)
        starts = sorted({date(d.year, d.month, 1) for d in days if d.month in months})
        return [
            (d, f"Jan {d.year}" if d.month == 1 else f"{d:%b}", d.month in (1, 7))
            for d in starts
            if days[0] <= d <= days[-1]
        ]
    step = max(1, -(-span // 6))
    return [
        (d, f"{d.day}&nbsp;{d:%b}", index % 2 == 0)
        for index, d in enumerate(days[0] + timedelta(days=n) for n in range(0, span + 1, step))
    ]


def line_chart(title: str, lines: Sequence[Line]) -> str:
    """Figures over time as one or two lines, with a label for each day on hover and every
    figure in a table behind a click."""
    days = sorted({day for line in lines for day in line.figures})
    ticks = scale(max(value for line in lines for value in line.figures.values()))
    span = max((days[-1] - days[0]).days, 1)

    def x(day: date) -> float:
        return 100 * (day - days[0]).days / span

    def y(value: float) -> float:
        return 100 - 100 * value / ticks[-1]

    grid = "".join(f'<line x1="0" x2="100" y1="{y(t):.2f}" y2="{y(t):.2f}"/>' for t in ticks)
    parts = [f'<span class="y" style="top:{y(t):.2f}%">{t:,}</span>' for t in ticks]
    parts += [
        f'<span class="x{"" if phone else " between"}" style="left:{x(day):.2f}%">{words}</span>'
        for day, words, phone in _ticks_along(days)
    ]
    drawn = ""
    for line in lines:
        points = " ".join(
            f"{x(day):.2f},{y(line.figures[day]):.2f}" for day in sorted(line.figures)
        )
        drawn += f'<polyline points="{points}" style="stroke:var({line.colour})"/>'
        last = max(line.figures)
        value = line.figures[last]
        parts.append(
            f'<span class="dot" style="left:{x(last):.2f}%;top:{y(value):.2f}%;'
            f'background:var({line.colour})"></span>'
            f'<span class="end" style="top:{y(value):.2f}%">'
            f'<i class="key" style="background:var({line.colour})"></i>'
            f"{line.name}: {number(value)}</span>"
        )
    # Each day's label shows while the pointer is nearer to it than to the next one.
    middles = [0.0, *((x(a) + x(b)) / 2 for a, b in pairwise(days)), 100.0]
    for day, start, end in zip(days, middles, middles[1:], strict=False):
        said = "<br>".join(f"{line.name}: {number(line.figures.get(day))}" for line in lines)
        parts.append(
            f'<span class="month {"early" if x(day) < 50 else "late"}" '
            f'style="left:{start:.2f}%;width:{end - start:.2f}%">'
            f"<b>{day_words(day)}<br>{said}</b></span>"
        )
    rows = [
        (day_words(day), *(number(line.figures.get(day)) for line in lines))
        for day in reversed(days)
    ]
    figures = table(title, ("Date", *(line.name for line in lines)), rows)
    return (
        f"<figure><figcaption>{title}</figcaption>"
        f'<div class="chart" aria-hidden="true"><svg viewBox="0 0 100 100" '
        f'preserveAspectRatio="none">{grid}{drawn}</svg>{"".join(parts)}</div>'
        f"<details><summary>Every figure in a table</summary>{figures}</details></figure>"
    )

"""Read the Department for Transport's statistics on public EV chargers (ADR 0045).

    uv run python -m pipeline.dft --out build/data/dft-statistics.json \\
        --previous previous/data/dft-statistics.json      # Fetch daily only

DfT publishes how many public chargers the UK has as spreadsheets on GOV.UK: one a month
(chargers by country and region) and several a quarter (by speed, kind of place, near
main roads, by council area, and electric vehicles per charger). These are DfT's own
figures, compiled by Zapmap from operators' data. They are kept in their own file, never
mixed with the operator data on the map. pipeline/uk_numbers.py makes a page from them, and
pipeline/council_areas.py shows the count for a council area beside this map's own.

A spreadsheet's address changes with every release, so each run asks the GOV.UK Content
API for the two pages that list them, and downloads only a spreadsheet whose address is
new. Most days that is two requests. Requests are at least 2 seconds apart, never retried
(the next daily run tries again), and only go to GOV.UK.

Each quarterly spreadsheet has a "machine-readable format" sheet with one figure on each
row, which is the sheet read here, found by its column headings. The monthly one leaves the
UK's 50 kW figure out of that sheet, so its sheets with a column for each country and region
are read instead, found by their titles. If a table cannot be had, or is not
laid out as expected, its last good copy is kept and the run says so. The committed copy
in pipeline/data/ is the last resort, so the page always has figures, with their date.

Exit codes: 0, every table is up to date; 2, at least one kept its last copy.
"""

import argparse
import io
import re
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from adapters.http import USER_AGENT
from pipeline.registry import ROOT

COMMITTED = ROOT / "pipeline" / "data" / "dft-statistics.json"
FILE = "data/dft-statistics.json"

API = "https://www.gov.uk/api/content"
FILES_HOST = "https://assets.publishing.service.gov.uk/"
MONTHLY_PAGE = "/government/statistics/developing-faster-indicators-of-transport-activity"
TABLES_PAGE = (
    "/government/statistical-data-sets/"
    "electric-vehicle-charging-infrastructure-statistics-data-tables-evci"
)
# The Content API allows 10 requests a second (its documentation, read 29 December 2026).
SECONDS_BETWEEN_REQUESTS = 2.0
# The largest spreadsheet DfT listed on 29 December 2026 was under 1 MB.
MAX_FILE_BYTES = 10_000_000
MAX_SHEETS_BYTES = 100_000_000

UK = "United Kingdom"
CHARGERS = "EV chargers"
RAPID_CHARGERS = "50kW+ EV chargers"
PER_100K = "EV chargers per 100k"
SPEEDS = ("Standard", "Standard plus", "Rapid", "Ultra-rapid")
AREAS = (
    UK,
    "England",
    "North East",
    "North West",
    "Yorkshire and The Humber",
    "East Midlands",
    "West Midlands",
    "East of England",
    "London",
    "South East",
    "South West",
    "Wales",
    "Scotland",
    "Northern Ireland",
)
NEAR_ROADS = tuple(
    f"{speed}{access}"
    for access in ("", " open-access")
    for speed in ("Rapid", "Ultra-rapid", "Total rapid and ultra-rapid")
)
VEHICLES = (
    "Number of public EV chargers",
    "Number of BEVs",
    "BEVs per public EV charger",
    "PiVs per public EV charger",
)
# DfT's own chargers figures start here; its earlier ones are indicative only (its
# frequently asked questions, 25 November 2026).
FIRST_DATE = date(2025, 1, 1)


class DftError(Exception):
    """A table could not be fetched, or is not laid out as expected."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Figure(_Model):
    """One figure: what it counts, on which day, with the numbers of DfT's notes on that day."""

    date: date
    # What the figure is for, such as ("London", "EV chargers").
    of: tuple[str, ...]
    # None where DfT marks it "[x]", not available.
    value: float | None
    notes: tuple[int, ...] = ()


class Table(_Model):
    title: str
    page_url: str
    file_url: str
    published: date
    # As DfT words it, such as "13 January 2027" or "February 2027".
    next_update: str | None
    sources: tuple[str, ...]
    # DfT's notes, word for word, by number, and the ones that go with the whole table.
    notes: dict[int, str]
    table_notes: tuple[int, ...]
    figures: tuple[Figure, ...]

    @property
    def newest(self) -> date:
        return max(figure.date for figure in self.figures)

    @property
    def dates(self) -> list[date]:
        return sorted({figure.date for figure in self.figures})

    def on(self, day: date) -> dict[tuple[str, ...], float | None]:
        return {figure.of: figure.value for figure in self.figures if figure.date == day}

    def notes_on(self, days: Iterable[date]) -> list[tuple[date, str]]:
        """DfT's notes on these days' figures, newest first, each once, under the newest
        of the days that carries it."""
        wanted, seen, found = set(days), set(), []
        for figure in sorted(self.figures, key=lambda figure: figure.date, reverse=True):
            for number in figure.notes if figure.date in wanted else ():
                if number not in seen:
                    seen.add(number)
                    found.append((figure.date, self.notes[number]))
        return found


class Statistics(_Model):
    """data/dft-statistics.json."""

    about: str = (
        "Department for Transport statistics on public EV chargers in the UK, not this "
        "project's data. Compiled by Zapmap from charge point operators' data."
    )
    licence: str = "Open Government Licence v3.0"
    licence_url: str = "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"
    # When GOV.UK was last asked for newer tables and answered for every one.
    checked_at: datetime
    monthly: Table
    speeds: Table
    places: Table
    roads: Table
    vehicles: Table
    councils: Table


@dataclass(frozen=True)
class Spec:
    """How to find one table, and what must be in it."""

    page: str
    # How the spreadsheet's file name starts, in lower case. The rest changes.
    file: str
    # What each row of the machine-readable sheet says its figure is for.
    columns: tuple[str, ...]
    # What the newest date must have, or a table in a new layout could pass unnoticed.
    expected: frozenset[tuple[str, ...]]
    keep: Callable[[Figure, date], bool] = lambda figure, newest: figure.date >= FIRST_DATE
    # Or how the title of each sheet with a column for each area starts, and what it counts.
    by_area: tuple[tuple[str, str], ...] = ()


def _keep_monthly(figure: Figure, newest: date) -> bool:
    """Every month for the UK, and only the newest for countries and regions."""
    area, _ = figure.of
    return figure.date >= FIRST_DATE and area in AREAS and (area == UK or figure.date == newest)


SPECS = {
    "monthly": Spec(
        MONTHLY_PAGE,
        "monthly_public_ev_chargers",
        (),
        frozenset((a, k) for a in AREAS for k in (CHARGERS, RAPID_CHARGERS, PER_100K)),
        _keep_monthly,
        (
            ("Monthly public EV chargers by country and region:", CHARGERS),
            ("Monthly public 50kW+ EV chargers by country and region:", RAPID_CHARGERS),
            ("Monthly public EV chargers per 100,000 population by country", PER_100K),
        ),
    ),
    "speeds": Spec(TABLES_PAGE, "evci0201_", ("Power Band",), frozenset((s,) for s in SPEEDS)),
    "places": Spec(
        TABLES_PAGE,
        "evci0301_",
        ("Location category", "Key"),
        frozenset((p, k) for p in ("On-Street", "Car Park") for k in (CHARGERS, RAPID_CHARGERS)),
        lambda figure, newest: figure.date == newest,
    ),
    "roads": Spec(TABLES_PAGE, "evci0303_", ("Key",), frozenset((k,) for k in NEAR_ROADS)),
    "vehicles": Spec(TABLES_PAGE, "evci0401_", ("Key",), frozenset((k,) for k in VEHICLES)),
    # Every council area, by its code from the Office for National Statistics. One in each
    # country must be there.
    "councils": Spec(
        TABLES_PAGE,
        "evci0102_",
        ("Local authority code", "Local authority", "Key"),
        frozenset(
            (code, name, key)
            for code, name in (
                ("E08000035", "Leeds"),
                ("N09000003", "Belfast"),
                ("S12000036", "City of Edinburgh"),
                ("W06000015", "Cardiff"),
            )
            for key in (CHARGERS, RAPID_CHARGERS)
        ),
        lambda figure, newest: figure.date == newest and figure.of[2] in (CHARGERS, RAPID_CHARGERS),
    ),
}


# Spreadsheets ---------------------------------------------------------------------------------

_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
NOTE_MARK = re.compile(r"\[notes? ([\d, ]+)\]")


def _text(element: ET.Element) -> str:
    """An element's words. ODS files write a space beside a link as an element of its own."""
    parts = [element.text or ""]
    for child in element:
        if child.tag in (f"{_TEXT}s", f"{_TEXT}tab", f"{_TEXT}line-break"):
            parts.append(" ")
        elif not child.tag.endswith("}annotation"):
            parts.append(_text(child))
        parts.append(child.tail or "")
    return "".join(parts)


def read_ods(content: bytes) -> dict[str, list[list[str]]]:
    """Every sheet's rows as text, by sheet name, without empty rows and trailing cells."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if archive.getinfo("content.xml").file_size > MAX_SHEETS_BYTES:
                raise DftError("the spreadsheet is far larger than expected")
            root = ET.fromstring(archive.read("content.xml"))
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise DftError(f"the file is not a readable .ods spreadsheet ({exc})") from None
    sheets = {}
    for sheet in root.iter(f"{_TABLE}table"):
        rows = []
        for row in sheet.iter(f"{_TABLE}table-row"):
            cells: list[str] = []
            empty = 0
            for cell in row:
                if cell.tag not in (f"{_TABLE}table-cell", f"{_TABLE}covered-table-cell"):
                    continue
                text = " ".join(" ".join(_text(part) for part in cell).split())
                repeated = int(cell.get(f"{_TABLE}number-columns-repeated", "1"))
                if text:
                    cells += [""] * empty + [text] * repeated
                    empty = 0
                else:
                    empty += repeated
            if cells:
                rows.append(cells)
        sheets[sheet.get(f"{_TABLE}name", "")] = rows
    return sheets


def _day(text: str) -> date:
    try:
        return datetime.strptime(text, "%d %B %Y").date()
    except ValueError:
        raise DftError(f"{text!r} is not a date such as 1 December 2026") from None


def _value(text: str) -> float | None:
    if text == "[x]":
        return None
    try:
        return float(text.replace(",", ""))
    except ValueError:
        raise DftError(f"{text!r} is not a number or [x]") from None


def _note_numbers(text: str) -> tuple[int, ...]:
    return tuple(int(n) for mark in NOTE_MARK.findall(text) for n in re.findall(r"\d+", mark))


def _after(cover: list[str], label: str) -> str | None:
    return next((line[len(label) :].strip() for line in cover if line.startswith(label)), None)


def _rows(sheet: list[list[str]], header: list[str]) -> Iterable[list[str]]:
    for row in sheet[sheet.index(header) + 1 :]:
        if len(row) != len(header):
            raise DftError(f"a row does not have {len(header)} cells: {row}")
        yield row


def _one_a_row(
    sheets: dict[str, list[list[str]]], columns: tuple[str, ...]
) -> tuple[list[str], list[Figure]]:
    """The title and figures of the machine-readable sheet."""
    header = ["Date", "Notes", *columns, "Value"]
    sheet = next((rows for rows in sheets.values() if header in rows), None)
    if sheet is None:
        raise DftError(f"no sheet has the columns {', '.join(header)}")
    return [sheet[0][0]], [
        Figure(
            date=_day(row[0]),
            of=tuple(row[2:-1]),
            value=_value(row[-1]),
            notes=_note_numbers(row[1]),
        )
        for row in _rows(sheet, header)
    ]


def _by_area(
    sheets: dict[str, list[list[str]]], wanted: tuple[tuple[str, str], ...]
) -> tuple[list[str], list[Figure]]:
    """The titles and figures of the sheets with a column for each country and region."""
    titles, figures = [], []
    for start, key in wanted:
        found = [
            (rows, header)
            for rows in sheets.values()
            for header in rows
            if rows[0][0].startswith(start) and header[:3] == ["Date", "Notes", UK]
        ]
        if len(found) != 1:
            raise DftError(
                f"{len(found)} sheets titled {start!r} have a column for the UK, not one"
            )
        sheet, header = found[0]
        titles.append(sheet[0][0])
        figures += [
            Figure(
                date=_day(row[0]),
                of=(area, key),
                value=_value(cell),
                notes=_note_numbers(row[1]),
            )
            for row in _rows(sheet, header)
            for area, cell in zip(header[2:], row[2:], strict=True)
        ]
    return titles, figures


def read_table(content: bytes, spec: Spec, *, page_url: str, file_url: str) -> Table:
    """The figures this project uses from one of DfT's spreadsheets."""
    sheets = read_ods(content)
    cover = [row[0] for row in sheets.get("Cover", []) if row[0]]
    published = _after(cover, "Last updated:")
    if not published:
        raise DftError("the Cover sheet does not say when the table was last updated")
    sources = []
    if "Sources" in cover:
        for line in cover[cover.index("Sources") + 1 :]:
            if line == "Contact details":
                break
            sources.append(line)

    if spec.by_area:
        titles, figures = _by_area(sheets, spec.by_area)
    else:
        titles, figures = _one_a_row(sheets, spec.columns)
    if not figures:
        raise DftError("the table has no figures")

    newest = max(figure.date for figure in figures)
    missing = spec.expected - {figure.of for figure in figures if figure.date == newest}
    if missing:
        raise DftError(f"nothing for {' / '.join(min(missing))} on {newest}")
    figures = [figure for figure in figures if spec.keep(figure, newest)]
    if len({(figure.date, figure.of) for figure in figures}) != len(figures):
        raise DftError("two rows give the same figure")

    notes = {
        int(row[0]): row[1] for row in sheets.get("Notes", []) if len(row) == 2 and row[0].isdigit()
    }
    table_notes = tuple(sorted({number for title in titles for number in _note_numbers(title)}))
    used = {*table_notes, *(number for figure in figures for number in figure.notes)}
    if used - notes.keys():
        raise DftError(f"the Notes sheet has no note {min(used - notes.keys())}")
    return Table(
        title=re.sub(r"^EVCI\w+: ", "", cover[0]),
        page_url=page_url,
        file_url=file_url,
        published=_day(published),
        next_update=_after(cover, "Next update:"),
        sources=tuple(sources),
        notes={number: notes[number] for number in sorted(used)},
        table_notes=table_notes,
        figures=tuple(figures),
    )


# GOV.UK ---------------------------------------------------------------------------------------


class GovUk:
    """Asks GOV.UK for one thing at a time, spaced out, and never twice."""

    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=60.0,
            transport=transport,
            follow_redirects=False,
        )
        self._sleep = sleep
        self._asked = False
        self._pages: dict[str, dict | DftError] = {}

    def _get(self, url: str) -> bytes:
        if self._asked:
            self._sleep(SECONDS_BETWEEN_REQUESTS)
        self._asked = True
        try:
            with self._client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise DftError(f"{url} answered HTTP {response.status_code}")
                content = b""
                for chunk in response.iter_bytes():
                    content += chunk
                    if len(content) > MAX_FILE_BYTES:
                        raise DftError(f"{url} is far larger than expected")
                return content
        except httpx.HTTPError as exc:
            raise DftError(f"{url} could not be fetched ({type(exc).__name__})") from None

    def _attachments(self, page: str) -> list[dict]:
        """The files a page lists. Each page is asked for once, whatever it answers."""
        if page not in self._pages:
            try:
                self._pages[page] = httpx.Response(200, content=self._get(API + page)).json()
            except DftError as exc:
                self._pages[page] = exc
            except ValueError:
                self._pages[page] = DftError(f"{API}{page} did not answer with JSON")
        found = self._pages[page]
        if isinstance(found, DftError):
            raise found
        try:
            return [{key: a[key] for key in ("url", "filename")} for a in _files(found)]
        except (KeyError, TypeError):
            raise DftError(f"{API}{page} does not list its files as expected") from None

    def find(self, spec: Spec) -> str:
        """The address of a table's newest spreadsheet."""
        urls = [
            a["url"]
            for a in self._attachments(spec.page)
            if a["filename"].lower().startswith(spec.file) and a["filename"].lower().endswith("ods")
        ]
        if len(urls) != 1:
            raise DftError(f"{len(urls)} files on {spec.page} start with {spec.file}, not one")
        if not urls[0].startswith(FILES_HOST):
            raise DftError(f"{urls[0]} is not on GOV.UK's file host")
        return urls[0]

    def table(self, spec: Spec, kept: Table | None) -> Table:
        """The newest table: the kept copy when its spreadsheet has not changed."""
        url = self.find(spec)
        if kept is not None and kept.file_url == url:
            return kept
        table = read_table(
            self._get(url), spec, page_url=f"https://www.gov.uk{spec.page}", file_url=url
        )
        if kept is not None and table.newest < kept.newest:
            raise DftError(f"{url} ends on {table.newest}, before the copy already here")
        return table


def _files(page: dict) -> list[dict]:
    return [a for a in page["details"]["attachments"] if a.get("url") and a.get("filename")]


def load(path: Path) -> Statistics | None:
    """A copy read earlier, or None if there is none that this version can read."""
    try:
        return Statistics.model_validate_json(path.read_bytes())
    except (FileNotFoundError, ValidationError):
        return None


def newest_copy(*paths: Path) -> Statistics:
    """The copy checked last, of these and the committed one."""
    copies = [copy for path in (*paths, COMMITTED) if (copy := load(path)) is not None]
    if not copies:
        raise DftError(f"no readable copy of DfT's tables, not even {COMMITTED.name}")
    return max(copies, key=lambda copy: copy.checked_at)


def refresh(kept: Statistics | None, gov_uk: GovUk, now: datetime) -> tuple[Statistics, list[str]]:
    """Every table, newest first where GOV.UK has a newer one, and what went wrong."""
    tables, problems = {}, []
    for name, spec in SPECS.items():
        copy = getattr(kept, name) if kept else None
        try:
            tables[name] = gov_uk.table(spec, copy)
        except DftError as exc:
            if copy is None:
                raise
            tables[name] = copy
            problems.append(f"{name}: {exc}; keeping the copy published {copy.published}")
    checked = now if not problems or kept is None else kept.checked_at
    return Statistics(checked_at=checked, **tables), problems


def main(
    argv: list[str] | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.dft", description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="file to write")
    parser.add_argument("--previous", type=Path, help="the file the last run wrote, if any")
    args = parser.parse_args(argv)
    try:
        kept = newest_copy(*([args.previous] if args.previous else []))
    except DftError:
        kept = None
    now = datetime.now(UTC).replace(microsecond=0)
    try:
        statistics, problems = refresh(kept, GovUk(transport, sleep), now)
    except DftError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(statistics.model_dump_json(indent=1) + "\n", encoding="utf-8")
    for name in SPECS:
        table = getattr(statistics, name)
        print(f"{name}: figures to {table.newest}, published {table.published}")
    for problem in problems:
        print(f"Problem: {problem}", file=sys.stderr)
    return 2 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

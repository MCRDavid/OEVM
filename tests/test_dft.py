"""DfT's statistics on public chargers and their page (ADR 0045)."""

import io
import json
import re
import zipfile
from datetime import UTC, date, datetime
from urllib.parse import urlsplit

import httpx
import pytest
from test_documents import loads_nothing_else, parse

from pipeline import dft, seo, uk_numbers
from pipeline.project import SITE_URL
from pipeline.registry import ROOT

FIXTURES = ROOT / "tests" / "fixtures" / "dft"
LISTS = {dft.MONTHLY_PAGE: "faster-indicators.json", dft.TABLES_PAGE: "evci-tables.json"}
NOW = datetime(2026, 12, 29, tzinfo=UTC)


class FakeGovUk:
    """Answers as GOV.UK did, with changes a test asks for."""

    def __init__(self, change=lambda url, content: content):
        self.asked: list[str] = []
        self.waits: list[float] = []
        self.change = change

    def answer(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert "OEVM" in request.headers["User-Agent"]
        self.asked.append(url)
        page = url.removeprefix(dft.API)
        name = LISTS.get(page, url.rsplit("/", 1)[-1])
        content = self.change(url, (FIXTURES / name).read_bytes())
        return (
            content if isinstance(content, httpx.Response) else httpx.Response(200, content=content)
        )

    def client(self) -> dft.GovUk:
        return dft.GovUk(httpx.MockTransport(self.answer), self.waits.append)

    def run(self, *args: str) -> int:
        transport = httpx.MockTransport(self.answer)
        return dft.main(list(args), transport=transport, sleep=self.waits.append)


@pytest.fixture(scope="module")
def statistics() -> dft.Statistics:
    found, problems = dft.refresh(None, FakeGovUk().client(), NOW)
    assert problems == []
    return found


def edited(content: bytes, *edits: tuple[str, str]) -> bytes:
    """A spreadsheet with some of its words changed."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "content.xml":
                text = data.decode()
                for before, after in edits:
                    assert before in text
                    text = text.replace(before, after)
                data = text.encode()
            new.writestr(name, data)
    return out.getvalue()


# Reading the tables ---------------------------------------------------------------------------


def test_the_figures_are_the_ones_dft_published(statistics):
    monthly = statistics.monthly
    december = monthly.on(date(2026, 12, 1))
    assert december["United Kingdom", "EV chargers"] == 128_430
    assert december["United Kingdom", "50kW+ EV chargers"] == 30_468
    assert december["London", "EV chargers per 100k"] == 354.2
    assert monthly.on(date(2025, 12, 1)) == {
        ("United Kingdom", "EV chargers"): 116_016,
        ("United Kingdom", "50kW+ EV chargers"): 26_737,
        ("United Kingdom", "EV chargers per 100k"): 167.5,
    }
    assert monthly.dates[0] == dft.FIRST_DATE and len(monthly.dates) == 24
    october = date(2026, 10, 1)
    assert [statistics.speeds.on(october)[(s,)] for s in dft.SPEEDS] == [
        61_339,
        33_677,
        14_387,
        15_335,
    ]
    assert statistics.places.on(october)["Supermarket", "50kW+ EV chargers"] == 3_827
    assert statistics.roads.on(october)[("Total rapid and ultra-rapid open-access",)] == 8_857
    july = statistics.vehicles.on(date(2026, 7, 1))
    assert july[("Number of BEVs",)] == 2_169_425 and july[("BEVs per public EV charger",)] == 18
    assert statistics.vehicles.on(october)[("Number of BEVs",)] is None
    councils = statistics.councils
    assert councils.dates == [october]
    assert councils.on(october)["E08000035", "Leeds", "EV chargers"] == 1_135


def test_every_table_adds_up_to_the_same_total(statistics):
    october = date(2026, 10, 1)
    total = statistics.monthly.on(october)["United Kingdom", "EV chargers"]
    assert sum(statistics.speeds.on(october).values()) == total
    places = statistics.places.on(october)
    assert sum(value for (_, key), value in places.items() if key == "EV chargers") == total
    now = statistics.monthly.on(statistics.monthly.newest)
    regions = dft.AREAS[2:11]
    for key in ("EV chargers", "50kW+ EV chargers"):
        assert sum(now[area, key] for area in regions) == now["England", key]


def test_dates_sources_and_notes_come_with_the_figures(statistics):
    monthly = statistics.monthly
    assert monthly.published == date(2026, 12, 9) and monthly.next_update == "13 January 2027"
    assert statistics.speeds.next_update == "February 2027"
    assert monthly.sources[0] == "Zapmap (EV chargers)"
    assert monthly.table_notes == (1, 2, 3)
    [(day, note)] = monthly.notes_on([date(2026, 12, 1)])
    assert day == date(2026, 12, 1) and "approximately 1,200 EV chargers" in note
    # A space written as its own element, beside a link, is kept.
    assert "from the Vehicle Licensing Statistics" in statistics.vehicles.notes[3]


def test_only_new_spreadsheets_are_downloaded_and_requests_are_spaced(statistics):
    first = FakeGovUk()
    dft.refresh(None, first.client(), NOW)
    assert len(first.asked) == 2 + len(dft.SPECS)
    assert first.waits == [dft.SECONDS_BETWEEN_REQUESTS] * (len(first.asked) - 1)
    again = FakeGovUk()
    later = NOW.replace(day=30)
    found, problems = dft.refresh(statistics, again.client(), later)
    assert again.asked == [dft.API + dft.MONTHLY_PAGE, dft.API + dft.TABLES_PAGE]
    assert not problems and found.checked_at == later and found.monthly == statistics.monthly


# When something is wrong ----------------------------------------------------------------------


def _older(statistics: dft.Statistics) -> dft.Statistics:
    """Copies whose spreadsheets have all been replaced since."""
    return statistics.model_copy(
        update={
            name: getattr(statistics, name).model_copy(update={"file_url": "https://old.example/"})
            for name in dft.SPECS
        }
    )


def only(part: str, change):
    return lambda url, content: change(content) if part in url else content


@pytest.mark.parametrize(
    ("part", "change", "problem"),
    [
        ("evci0201", lambda c: httpx.Response(503), "HTTP 503"),
        ("evci0201", lambda c: httpx.Response(302, headers={"Location": "/"}), "HTTP 302"),
        ("evci0201", lambda c: b"<html>Sorry</html>", "not a readable .ods"),
        ("evci0201", lambda c: b"0" * (dft.MAX_FILE_BYTES + 1), "far larger"),
        ("evci0201", lambda c: edited(c, ("Power Band", "Speed")), "no sheet has the columns"),
        ("evci0201", lambda c: edited(c, (">Ultra-rapid<", ">Hyper<")), "nothing for Ultra-rapid"),
        ("evci0201", lambda c: edited(c, (">61,339<", ">many<")), "not a number"),
        ("evci0201", lambda c: edited(c, ("1 October 2026", "Autumn")), "not a date"),
        ("evci0201", lambda c: edited(c, ("Last updated", "Changed")), "when the table was last"),
        ("evci0201", lambda c: edited(c, ("[note 5]", "[note 9]")), "no note 9"),
        (dft.TABLES_PAGE, lambda c: b"not JSON", "did not answer with JSON"),
        (dft.TABLES_PAGE, lambda c: b"{}", "list its files"),
        (dft.TABLES_PAGE, lambda c: c.replace(b"evci0201_", b"evci0299_"), "0 files"),
        (
            dft.TABLES_PAGE,
            lambda c: c.replace(
                b"https://assets.publishing.service.gov.uk/", b"https://a.example/"
            ),
            "file host",
        ),
    ],
)
def test_a_table_that_cannot_be_read_keeps_its_last_copy(statistics, part, change, problem):
    kept = _older(statistics)
    gov_uk = FakeGovUk(only(part, change)).client()
    found, problems = dft.refresh(kept, gov_uk, NOW.replace(day=30))
    assert found.speeds == kept.speeds
    assert found.monthly.file_url.startswith(dft.FILES_HOST), "the other page's table is newer"
    assert problems[0].startswith("speeds: ") and problem in problems[0]
    assert found.checked_at == kept.checked_at, "it was not checked in full"


def test_a_monthly_table_without_the_uk_column_is_refused(statistics):
    change = only("Monthly_public", lambda c: edited(c, (">United Kingdom<", ">UK<")))
    _, problems = dft.refresh(_older(statistics), FakeGovUk(change).client(), NOW)
    assert len(problems) == 1 and "a column for the UK" in problems[0]


def test_an_older_table_never_replaces_a_newer_one(statistics):
    newer = statistics.speeds.model_copy(
        update={
            "file_url": "https://old.example/",
            "figures": (
                *statistics.speeds.figures,
                *(dft.Figure(date=date(2027, 1, 1), of=(s,), value=1) for s in dft.SPEEDS),
            ),
        }
    )
    kept = statistics.model_copy(update={"speeds": newer})
    found, problems = dft.refresh(kept, FakeGovUk().client(), NOW)
    assert found.speeds == newer and "before the copy already here" in problems[0]


def test_a_lost_connection_is_said_plainly(statistics):
    def fail(request):
        raise httpx.ConnectError("no route")

    gov_uk = dft.GovUk(httpx.MockTransport(fail), lambda _s: None)
    found, problems = dft.refresh(statistics, gov_uk, NOW)
    assert found == statistics and len(problems) == len(dft.SPECS)
    assert "could not be fetched (ConnectError)" in problems[0]


def test_the_command_writes_a_file_the_next_run_and_the_page_can_read(
    statistics, tmp_path, capsys, monkeypatch
):
    out = tmp_path / dft.FILE
    assert FakeGovUk().run("--out", str(out)) == 0
    assert "monthly: figures to 2026-12-01" in capsys.readouterr().out
    assert dft.load(out).monthly == statistics.monthly
    assert dft.newest_copy(out, dft.COMMITTED).checked_at == dft.load(out).checked_at
    down = FakeGovUk(lambda url, content: httpx.Response(500))
    assert down.run("--out", str(out), "--previous", str(out)) == 2
    assert dft.load(out).monthly == statistics.monthly
    assert "keeping the copy published 2026-12-09" in capsys.readouterr().err
    # With no copy at all there is nothing to write.
    monkeypatch.setattr(dft, "COMMITTED", tmp_path / "none.json")
    assert down.run("--out", str(tmp_path / "new.json")) == 1
    assert not (tmp_path / "new.json").exists()
    with pytest.raises(dft.DftError, match="no readable copy"):
        dft.newest_copy(tmp_path / "missing.json")


def test_the_committed_copy_is_readable_and_never_replaced_by_a_broken_one(tmp_path):
    (tmp_path / "broken.json").write_text("{}", encoding="utf-8")
    copy = dft.newest_copy(tmp_path / "broken.json")
    assert copy == dft.load(dft.COMMITTED)
    assert copy.monthly.newest >= date(2026, 12, 1)


# The page -------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def page(statistics) -> str:
    return uk_numbers.render(statistics)


def words(page: str) -> str:
    return " ".join(" ".join(parse(page).text).split()).replace("\u2019", "'")


def test_the_page_says_first_whose_figures_these_are(page):
    text = words(page)
    assert "the UK had 128,430 public EV chargers on 1 December 2026, 12,414 more" in text
    assert "(up 10.7%)" in text
    said = text.index("These are DfT's figures, not this map's.")
    assert said < text.index("Month by month")
    assert "Neither has checked or endorses this page." in text


def test_the_page_credits_dft_zapmap_and_the_licence(page, statistics):
    assert "Source: Department for Transport. Contains public sector information licensed" in words(
        page
    )
    assert f'href="{statistics.licence_url}"' in page
    for name in uk_numbers.TABLES:
        table = getattr(statistics, name)
        assert f'href="{table.file_url}"' in page and f'href="{table.page_url}"' in page
        for source in table.sources:
            assert source in words(page)
    assert "uk-charging-in-numbers/" in (ROOT / "DATA_LICENCES.md").read_text(encoding="utf-8")


def test_dfts_notes_on_the_dates_shown_are_in_view(page):
    in_view = re.sub(r"<details>.*?</details>", "", page, flags=re.S)
    for part in ("approximately 1,200 EV chargers", "approximately 1,270", "approximately 450"):
        assert part in in_view
    assert 'href="#corrections"' in in_view and 'id="corrections"' in in_view


def test_the_page_has_a_table_for_every_figure_in_the_chart(page, statistics):
    text = words(page)
    for figure in statistics.monthly.figures:
        if figure.of in ((dft.UK, dft.CHARGERS), (dft.UK, dft.RAPID_CHARGERS)):
            assert f"{figure.value:,.0f}" in text
    assert "DfT had not yet added vehicle numbers for 1 October 2026." in text


def test_the_page_has_no_scripts_and_only_links_to_named_sources(page):
    assert loads_nothing_else(page)
    assert not {"script", "img", "iframe"} & set(parse(page).tags)
    assert chr(0x2014) not in page
    assert f'<link rel="canonical" href="{SITE_URL}uk-charging-in-numbers/">' in page
    described = re.search(r'<meta name="description" content="([^"]+)">', page).group(1)
    assert 50 < len(described) <= seo.DESCRIPTION_LENGTH and not described.endswith("…")
    hosts = {urlsplit(href).hostname for href in parse(page).hrefs} - {None}
    assert hosts == {
        "www.gov.uk",
        "assets.publishing.service.gov.uk",
        "www.nationalarchives.gov.uk",
        "osr.statisticsauthority.gov.uk",
        "github.com",
    }


def test_text_from_the_tables_is_shown_as_text(statistics):
    odd = json.loads(statistics.model_dump_json().replace("Supermarket", "<script>alert(1)"))
    page = uk_numbers.render(dft.Statistics.model_validate(odd))
    assert "<script" not in page and "&lt;script&gt;alert(1)" in page


def test_the_page_copes_with_falls_gaps_and_a_first_year(statistics):
    monthly = statistics.monthly
    newest = monthly.newest

    def with_monthly(figures, **changes):
        table = monthly.model_copy(update={"figures": tuple(figures), **changes})
        return statistics.model_copy(update={"monthly": table})

    fallen = with_monthly(
        f.model_copy(update={"value": 100_000.0})
        if f.date == newest and f.of == (dft.UK, dft.CHARGERS)
        else f
        for f in monthly.figures
    )
    assert "16,016 fewer than a year before (down 13.8%)" in words(uk_numbers.render(fallen))
    recent = with_monthly(
        f.model_copy(update={"notes": ()}) for f in monthly.figures if f.date > date(2026, 6, 1)
    )
    text = words(uk_numbers.render(recent))
    assert "on 1 December 2026. These are DfT's figures" in text and "year before" not in text
    vehicles = statistics.vehicles.model_copy(
        update={
            "figures": tuple(
                f.model_copy(update={"value": None}) for f in statistics.vehicles.figures
            )
        }
    )
    page = uk_numbers.render(statistics.model_copy(update={"vehicles": vehicles}))
    assert "Electric vehicles for each charger" not in page


@pytest.mark.parametrize("largest", [900, 30_468, 86_900, 128_430, 131_000, 400_000, 1_000_000])
def test_the_chart_leaves_room_above_its_last_point(largest):
    ticks = uk_numbers._scale(largest)
    assert ticks[0] == 0 and ticks[-1] * 0.87 >= largest * 0.999 and len(ticks) <= 6


def test_the_build_uses_the_newest_copy(statistics, tmp_path):
    first = uk_numbers.write(tmp_path)
    assert first == tmp_path / "uk-charging-in-numbers" / "index.html"
    later = statistics.model_copy(update={"checked_at": datetime(2030, 1, 2, tzinfo=UTC)})
    (tmp_path / "data").mkdir()
    (tmp_path / dft.FILE).write_text(later.model_dump_json(), encoding="utf-8")
    assert "2&nbsp;January&nbsp;2030" in uk_numbers.write(tmp_path).read_text(encoding="utf-8")

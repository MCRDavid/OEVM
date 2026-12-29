"""The This map in numbers page (pipeline/our_numbers.py, ADR 0046)."""

import re
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit

import pytest
from test_dft import words
from test_documents import loads_nothing_else, parse

from pipeline import charts, dft, our_numbers, our_statistics, seo
from pipeline.our_statistics import Day, NetworkDay, OurStatistics
from pipeline.project import SITE_URL


@pytest.fixture(scope="module")
def official():
    return dft.load(dft.COMMITTED)


@pytest.fixture(scope="module")
def ours():
    kept = our_statistics.load(our_statistics.COMMITTED)
    days = tuple(day for day in kept.days if day.date <= date(2026, 12, 28))
    return kept.model_copy(update={"days": days})


@pytest.fixture(scope="module")
def page(ours, official):
    return our_numbers.render(ours, official)


def a_day(day: date, **networks: int) -> Day:
    return Day(
        date=day,
        made_at=datetime(day.year, day.month, day.day, 4, 24, tzinfo=UTC),
        networks={
            name: NetworkDay(sites=1, chargers=n, speeds={"rapid": n}, statuses={"available": n})
            for name, n in networks.items()
        },
    )


def record(*days: Day) -> OurStatistics:
    return OurStatistics(names={"one": "Network <One>", "two": "Network Two"}, days=days)


def test_the_page_says_first_that_it_counts_the_map_and_not_the_uk(page):
    text = words(page)
    assert "On 28 December 2026 this map held 89,875 EV chargers from 52 networks" in text
    said = text.index("This counts what is on this map, not every public charger in the UK.")
    assert said < text.index("Day by day")
    assert "This is not how fast the UK is getting new chargers." in text


def test_the_two_counts_are_paired_by_date(page, ours, official):
    (pair,) = our_numbers.pairs(ours, official.monthly)
    assert (pair.theirs, pair.ours.date) == (date(2026, 12, 1), date(2026, 12, 1))
    text = words(page)
    assert "1 December 2026 All 128,430 76,747" in re.sub(r"\s+", " ", text)
    assert "its figures for 1 October 2026 and this map's for 28 December 2026" in text
    assert "The dates differ, so the shares compare better" in text


def test_a_day_too_far_from_dfts_is_not_paired(official):
    newest = official.monthly.newest
    near = record(a_day(newest + timedelta(days=3), one=5))
    assert [pair.theirs for pair in our_numbers.pairs(near, official.monthly)] == [newest]
    assert "this map: 4 December 2026" in words(our_numbers.render(near, official))
    far = record(a_day(newest + timedelta(days=4), one=5))
    assert our_numbers.pairs(far, official.monthly) == []
    assert "The two counts on the same dates" not in our_numbers.render(far, official)


def test_speeds_are_compared_on_the_same_date_once_there_is_one(official):
    newest = official.speeds.newest
    text = words(our_numbers.render(record(a_day(newest, one=5)), official))
    assert "The dates differ" not in text


def test_every_large_change_is_listed_newest_first(official):
    first = date(2026, 12, 1)
    counts = [{"one": 900}, {"one": 900, "two": 10}, {"one": 401}, {"one": 400, "two": 11}]
    kept = record(*(a_day(first + timedelta(days=n), **c) for n, c in enumerate(counts)))
    text = words(our_numbers.render(kept, official))
    said = [
        "Network Two 4 December 2026 Back, with 11 chargers.",
        "Network Two 3 December 2026 Not on the map; it had 10 chargers the day before.",
        "Network Two 2 December 2026 Added, with 10 chargers.",
    ]
    text = re.sub(r"\s+", " ", text)
    places = [text.index(line) for line in said]
    assert places == sorted(places)
    # 499 fewer is not a large change.
    assert "From 900 to 401" not in text


def test_known_changes_name_networks_and_days_in_the_record(ours):
    days = {day.date: day for day in ours.days}
    listed = our_numbers._changes(ours)
    for (day, network), said in our_numbers.KNOWN_CHANGES.items():
        assert day in days and network in ours.names
        assert any(said in change for _, _, change in listed)


def test_the_page_gives_the_same_shares_and_every_network(page, ours):
    text = words(page)
    for name in (ours.names[i] for i in ours.days[-1].networks):
        assert name in text
    assert "Counted from a copy the network sent: Zest, Connekt." in text


def test_dfts_notes_and_licence_come_with_its_figures(page, official):
    in_view = re.sub(r"<details>.*?</details>", "", page, flags=re.S)
    assert "approximately 1,200 EV chargers" in in_view
    assert f'href="{official.licence_url}"' in page
    assert "does not show that either count is wrong" in words(page)


def test_the_page_has_no_scripts_and_shows_text_as_text(page, official):
    assert loads_nothing_else(page)
    assert not {"script", "img", "iframe"} & set(parse(page).tags)
    assert chr(0x2014) not in page
    assert f'<link rel="canonical" href="{SITE_URL}map-in-numbers/">' in page
    described = re.search(r'<meta name="description" content="([^"]+)">', page).group(1)
    assert 50 < len(described) <= seo.DESCRIPTION_LENGTH and not described.endswith("…")
    hosts = {urlsplit(href).hostname for href in parse(page).hrefs} - {None}
    assert hosts == {"www.nationalarchives.gov.uk", "github.com"}
    odd = our_numbers.render(record(a_day(date(2026, 12, 1), one=5)), official)
    assert "Network &lt;One&gt;" in odd and "<One>" not in odd


def test_a_chart_of_years_keeps_its_newest_day_and_few_points():
    days = [date(2027, 1, 1) + timedelta(days=n) for n in range(1000)]
    kept = charts.thinned(days)
    assert len(kept) == 100 and kept[-1] == days[-1] and kept == sorted(kept)
    assert charts.thinned(days[:30]) == days[:30]


def test_the_build_uses_every_day_of_its_own_file(tmp_path):
    (tmp_path / "data").mkdir()
    later = record(a_day(date(2030, 1, 2), one=1234))
    (tmp_path / our_statistics.FILE).write_text(later.text(), encoding="utf-8")
    text = words(our_numbers.write(tmp_path).read_text(encoding="utf-8"))
    assert "On 2 January 2030 this map held 1,234 EV chargers from 1 networks" in text
    assert "The record starts on 29 November 2026." in text

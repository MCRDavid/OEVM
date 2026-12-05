"""Connected Kerb's CPMS Public API, read by adapters/connected_kerb.py (no network)."""

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from adapters import connected_kerb
from adapters.http import FeedError, PoliteClient
from adapters.ocpi_221.normalise import IssueLog
from adapters.progress import NO_PROGRESS
from adapters.replay import ReplayTransport
from pipeline import publish, run
from pipeline.geography import place_in_uk
from pipeline.pricing import describe_tariff, energy_range, varies_text, varies_with, week_prices
from pipeline.registry import load_registry
from schema.models import Tariff
from schema.operator import OperatorConfig

FIXTURES = Path(__file__).parent / "fixtures" / "connected_kerb"
WHEN = datetime(2026, 12, 1, 23, 45, tzinfo=UTC)
PREFIX = "connected_kerb:GB:CK0:"
POOLS = "https://api.cpms.connectedkerb.co.uk/api/2.2.1/v1/charging-pools"
TARIFFS = "https://api.cpms.connectedkerb.co.uk/api/2.2.1/v1/tariffs"
# Records are found by what they hold rather than by id, so no long id sits in this file.
ARCHIVED_NAME = "Weston Way [Archived"
WELLINGTON_NAME = "Wellington Street"
WHITING_NAME = "Whiting Avenue, Barking"
# The tariff that lists 59p, 59p, 69p and 69p per kWh including VAT, with no conditions,
# and one with a single price (finding of 2026-12-01).
FOUR_PRICES = [0.4917, 0.4917, 0.575, 0.575]
ONE_PRICE = [0.4417]


def config(**update) -> OperatorConfig:
    return load_registry()["connected_kerb"].model_copy(update=update)


def replay(cfg: OperatorConfig | None = None):
    sleeps: list[float] = []
    transport = ReplayTransport(FIXTURES)
    result = run.run_operator(
        cfg or config(), transport=transport, sleep=sleeps.append, key=run.FIXTURE_KEY
    )
    return result, transport, sleeps


def recorded(name: str) -> list[dict]:
    path = FIXTURES / f"{name}_page1.json"
    return json.loads(path.read_text(encoding="utf-8"))["response"]["body"]["data"]


def tariff(result, wanted: str) -> Tariff:
    (found,) = [t for t in result.tariffs if t.id == wanted]
    return found


def pool_id(name: str) -> str:
    (raw,) = [p for p in recorded("pools") if p["name"].startswith(name)]
    return PREFIX + raw["id"]


def tariff_id(prices: list[float]) -> str:
    (raw,) = [
        t
        for t in recorded("tariffs")
        if [c["price"] for e in t["elements"] for c in e["price_components"]] == prices
    ]
    return PREFIX + raw["id"]


def test_pools_then_tariffs_are_read_a_page_of_1000_each_four_seconds_apart():
    result, transport, sleeps = replay()
    assert transport.requested == [f"{POOLS}?limit=1000&page=1", f"{TARIFFS}?limit=1000&page=1"]
    assert result.complete and result.requests == 2
    assert result.modules["locations"].total_reported == 8
    assert result.modules["tariffs"].total_reported == 7
    # X-RateLimit-Limit 20 with a 60 second reset: 3 seconds each, plus the 1 second margin.
    assert config().rate_limit.min_seconds_between_requests == 4
    assert len(sleeps) == 1 and 3.9 < sleeps[0] <= 4


def test_pools_convert_as_ocpi_locations_with_connected_kerbs_party():
    result, _, _ = replay()
    assert len(result.locations) == 7
    assert all(location.id.startswith(PREFIX) for location in result.locations)
    assert all(location.address.country == "GBR" for location in result.locations)
    statuses = Counter(e.status for loc in result.locations for e in loc.evses)
    assert set(statuses) == {
        "available",
        "charging",
        "inoperative",
        "out_of_order",
        "planned",
        "removed",
        "unknown",
    }
    power = Counter(
        (c.power_type, c.max_kw)
        for loc in result.locations
        for e in loc.evses
        for c in e.connectors
    )
    assert set(power) == {
        ("ac_1_phase", 7.36),
        ("ac_1_phase", 12.8),
        ("ac_3_phase", 11.04),
        ("ac_3_phase", 22.08),
        ("dc", 50.0),
        ("dc", 75.0),
    }
    tariffs = {t.id for t in result.tariffs}
    connectors = [c for loc in result.locations for e in loc.evses for c in e.connectors]
    assert connectors and all(c.tariff_ids and set(c.tariff_ids) <= tariffs for c in connectors)
    for location in result.locations:
        point = location.coordinates
        assert place_in_uk(point.latitude, point.longitude, location.address.postal_code)


def test_an_archived_pool_with_publish_false_is_not_kept():
    """Finding of 2026-12-01: 47 pools, all archived, have publish set to false."""
    (raw,) = [p for p in recorded("pools") if p["publish"] is False]
    assert "[Archived" in raw["name"]
    result, _, _ = replay()
    assert result.dropped_location_ids == [pool_id(ARCHIVED_NAME)]
    assert "location not kept: publish is false" in result.issues


def test_a_pool_with_no_evses_and_directions_as_one_object_is_shown_as_published():
    assert all(isinstance(p.get("directions", {}), dict) for p in recorded("pools"))
    result, _, _ = replay()
    (site,) = [loc for loc in result.locations if loc.id == pool_id(WHITING_NAME)]
    assert site.evses == [] and site.directions == "Opposite Whiting Ave Sports Area"
    expected = "location directions is one DisplayText object, not a list; read as a list of one"
    assert f"{expected} (3 times)" in result.issues


def test_400_volt_single_phase_connectors_are_worked_out_as_published():
    """Finding of 2026-12-01: no line_to_line_voltage decision, so 400 V gives 12.8 kW."""
    assert config().line_to_line_voltage is None
    result, _, _ = replay()
    (site,) = [loc for loc in result.locations if loc.id == pool_id(WELLINGTON_NAME)]
    kw = Counter(c.max_kw for e in site.evses for c in e.connectors)
    assert kw[12.8] == 4


def test_step_size_is_read_from_stepsize():
    sent = [c for t in recorded("tariffs") for e in t["elements"] for c in e["price_components"]]
    assert all("stepSize" in c and "step_size" not in c for c in sent)
    result, _, _ = replay()
    read = [c for t in result.tariffs for e in t.elements for c in e.price_components]
    assert [c.step_size for c in read] == [c["stepSize"] for c in sent]
    # Records that are not of the expected shape are passed on unchanged.
    assert connected_kerb.ocpi_tariff("x") == "x"
    assert connected_kerb.ocpi_tariff({"id": "a", "elements": None}) == {
        "id": "a",
        "elements": None,
    }
    both = {"elements": [{"price_components": [{"stepSize": 1, "step_size": 5}]}]}
    assert connected_kerb.ocpi_tariff(both) == both


def test_tariffs_listing_several_prices_with_no_conditions_show_the_range():
    """Finding of 2026-12-01 and the owner's decision of 2026-12-01 (ADR 0036)."""
    result, _, _ = replay()
    marked = {t.id for t in result.tariffs if t.untimed_elements}
    assert len(marked) == 3 and tariff_id(FOUR_PRICES) in marked
    four = tariff(result, tariff_id(FOUR_PRICES))
    assert describe_tariff(four).text == "59p to 69p per kWh including VAT"
    assert varies_text(varies_with(four)) == ("Price depends on conditions the feed does not give.")
    low, high, vat = energy_range(four)
    assert (str(low), str(high), vat) == ("0.59", "0.69", True)
    assert week_prices(four) is None
    single = tariff(result, tariff_id(ONE_PRICE))
    assert (
        not single.untimed_elements and describe_tariff(single).text == "53p per kWh including VAT"
    )
    assert (
        "tariff elements give different prices with no conditions; every one shown as a price "
        "that may apply under the decision recorded in the operator file (3 times)"
    ) in result.issues

    # Without the decision only the first price is read, as OCPI 2.2.1 says.
    result, _, _ = replay(config(untimed_price_elements=None))
    assert not any(t.untimed_elements for t in result.tariffs)
    first = tariff(result, tariff_id(FOUR_PRICES))
    assert describe_tariff(first).text == "59p per kWh including VAT"
    assert varies_with(first) == []


def test_only_a_tariff_with_several_unconditioned_elements_can_be_marked():
    four = replay()[0]
    data = tariff(four, tariff_id(FOUR_PRICES)).model_dump()
    with pytest.raises(ValueError, match="two or more elements with no conditions"):
        Tariff.model_validate({**data, "elements": data["elements"][:1]})
    timed = [
        {**data["elements"][0], "restrictions": {"start_time": "07:00", "end_time": "19:00"}},
        *data["elements"][1:],
    ]
    with pytest.raises(ValueError, match="two or more elements with no conditions"):
        Tariff.model_validate({**data, "elements": timed})


def test_only_connected_kerb_carries_an_untimed_price_elements_decision():
    operators = load_registry()
    decided = {
        i: str(c.untimed_price_elements.decided)
        for i, c in operators.items()
        if c.untimed_price_elements
    }
    assert decided == {"connected_kerb": "2026-12-01"}


def _pool(number: int) -> dict:
    return {"id": f"p{number}", "evses": []}


def _client(pages: dict[int, dict]) -> tuple[PoliteClient, list[str]]:
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        page = int(request.url.params["page"])
        return httpx.Response(200, json=pages[page]) if page in pages else httpx.Response(404)

    client = PoliteClient(
        config(), transport=httpx.MockTransport(answer), sleep=lambda _s: None, key="k"
    )
    return client, asked


def _body(page: int, data: list, total: int, pages: int) -> dict:
    pagination = {"page": page, "limit": 2, "totalPages": pages, "totalCount": total}
    return {"pagination": pagination, "data": data}


def test_every_page_is_read_up_to_total_pages():
    pages = {
        1: _body(1, [_pool(1), _pool(2)], 5, 3),
        2: _body(2, [_pool(3), _pool(4)], 5, 3),
        3: _body(3, [_pool(5)], 5, 3),
    }
    client, asked = _client(pages)
    with client:
        fetched = connected_kerb.fetch_pages(
            client, "locations", POOLS, page_size=2, max_pages=None, progress=NO_PROGRESS
        )
    assert [r["id"] for r in fetched.records] == ["p1", "p2", "p3", "p4", "p5"]
    assert asked == [f"{POOLS}?limit=2&page={n}" for n in (1, 2, 3)]
    assert fetched.complete and fetched.total_reported == 5 and len(fetched.pages) == 3


def test_max_pages_stops_early_and_marks_the_fetch_incomplete():
    pages = {1: _body(1, [_pool(1), _pool(2)], 4, 2), 2: _body(2, [_pool(3), _pool(4)], 4, 2)}
    client, asked = _client(pages)
    with client:
        fetched = connected_kerb.fetch_pages(
            client, "locations", POOLS, page_size=2, max_pages=1, progress=NO_PROGRESS
        )
    assert len(asked) == 1 and len(fetched.records) == 2 and not fetched.complete


def test_a_fetch_with_fewer_records_than_total_count_fails_with_what_it_read():
    pages = {1: _body(1, [_pool(1), _pool(2)], 5, 1)}
    client, _ = _client(pages)
    with client, pytest.raises(FeedError, match="reported 5 records but sent 2") as caught:
        connected_kerb.fetch_pages(
            client, "locations", POOLS, page_size=2, max_pages=None, progress=NO_PROGRESS
        )
    assert len(caught.value.partial.records) == 2


def _reads(reads: list[dict[int, dict]]) -> tuple[PoliteClient, list[str]]:
    """A client whose pages change from one whole read to the next: each request for page 1
    starts the next read."""
    asked: list[str] = []
    current = [-1]

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        page = int(request.url.params["page"])
        if page == 1:
            current[0] += 1
        return httpx.Response(200, json=reads[current[0]][page])

    client = PoliteClient(
        config(), transport=httpx.MockTransport(answer), sleep=lambda _s: None, key="k"
    )
    return client, asked


def test_records_that_moved_between_pages_are_read_again_keeping_the_last_copy():
    # Finding of 2026-12-03: one record came twice and pushed another out of the pages.
    first = {
        1: _body(1, [_pool(1), _pool(2)], 5, 3),
        2: _body(2, [_pool(2), _pool(4)], 5, 3),
        3: _body(3, [_pool(5)], 5, 3),
    }
    second = {
        1: _body(1, [_pool(1), {**_pool(2), "name": "read again"}], 5, 3),
        2: _body(2, [_pool(3), _pool(4)], 5, 3),
        3: _body(3, [_pool(5)], 5, 3),
    }
    client, asked = _reads([first, second])
    issues = IssueLog()
    with client:
        fetched = connected_kerb.fetch_pages(
            client,
            "locations",
            POOLS,
            page_size=2,
            max_pages=None,
            progress=NO_PROGRESS,
            issues=issues,
        )
    assert asked == [f"{POOLS}?limit=2&page={n}" for n in (1, 2, 3, 1, 2, 3)]
    assert sorted(r["id"] for r in fetched.records) == ["p1", "p2", "p3", "p4", "p5"]
    assert [r.get("name") for r in fetched.records if r["id"] == "p2"] == ["read again"]
    assert fetched.complete and fetched.total_reported == 5 and len(fetched.pages) == 6
    assert issues.lines() == [
        "locations: 4 different records of the 5 reported, as records moved between pages "
        "while they were read; every page read again"
    ]


def test_a_read_with_every_record_once_is_kept_as_sent_with_no_second_read():
    pages = {1: _body(1, [_pool(2), _pool(1)], 3, 2), 2: _body(2, [{"evses": []}], 3, 2)}
    client, asked = _client(pages)
    issues = IssueLog()
    with client:
        fetched = connected_kerb.fetch_pages(
            client,
            "locations",
            POOLS,
            page_size=2,
            max_pages=None,
            progress=NO_PROGRESS,
            issues=issues,
        )
    assert len(asked) == 2 and issues.lines() == []
    assert fetched.records == [_pool(2), _pool(1), {"evses": []}]


def test_records_still_missing_after_every_read_fail_with_what_was_read():
    overlapping = {
        1: _body(1, [_pool(1), _pool(2)], 5, 3),
        2: _body(2, [_pool(2), _pool(4)], 5, 3),
        3: _body(3, [_pool(5)], 5, 3),
    }
    client, asked = _reads([overlapping] * connected_kerb.MAX_READS)
    with (
        client,
        pytest.raises(
            FeedError,
            match=(
                f"reported 5 records but sent 4 different ones in {connected_kerb.MAX_READS} reads"
            ),
        ) as caught,
    ):
        connected_kerb.fetch_pages(
            client, "locations", POOLS, page_size=2, max_pages=None, progress=NO_PROGRESS
        )
    assert len(asked) == 3 * connected_kerb.MAX_READS
    assert sorted(r["id"] for r in caught.value.partial.records) == ["p1", "p2", "p4", "p5"]


def test_a_refused_page_or_a_body_without_data_fails():
    client, _ = _client({1: _body(1, [_pool(1), _pool(2)], 4, 2)})
    with client, pytest.raises(FeedError, match="HTTP 404") as caught:
        connected_kerb.fetch_pages(
            client, "locations", POOLS, page_size=2, max_pages=None, progress=NO_PROGRESS
        )
    assert len(caught.value.partial.records) == 2
    client, _ = _client({1: {"pagination": {}, "data": None}})
    with client, pytest.raises(FeedError, match="no list of records"):
        connected_kerb.fetch_pages(
            client, "locations", POOLS, page_size=2, max_pages=None, progress=NO_PROGRESS
        )


def test_a_status_refresh_reads_the_pools_alone_and_date_from_is_refused():
    transport = ReplayTransport(FIXTURES)
    with PoliteClient(config(), transport=transport, sleep=lambda _s: None, key="k") as client:
        result = connected_kerb.fetch(config(), client, statuses_only=True)
        assert transport.requested == [f"{POOLS}?limit=1000&page=1"]
        assert result.statuses_only and result.tariffs == [] and len(result.locations) == 7
        with pytest.raises(FeedError, match="no date_from"):
            connected_kerb.fetch(config(), client, date_from=WHEN)


def test_published_files_carry_the_attribution_and_ranges_with_from_labels(tmp_path):
    operators = load_registry()
    result, _, _ = replay()
    publish.publish([result], operators, tmp_path, mode="fixtures", generated_at=WHEN)
    data = tmp_path / "data"
    statement = " ".join(operators["connected_kerb"].attribution.split())
    layer = json.loads((data / "locations.geojson").read_text(encoding="utf-8"))
    assert statement in layer["attribution"]
    assert len(layer["features"]) == 7
    (site,) = [
        f["properties"]
        for f in layer["features"]
        if f["properties"]["id"] == pool_id(WELLINGTON_NAME)
    ]
    # Each connector names 49p to 53p, 59p to 69p and 59p to 69p tariffs: the lowest is 49p,
    # which applies only under conditions the feed does not give.
    assert {c["lt"] for c in site["cons"]} == {"from 49p"}
    assert {c.get("sch") for c in site["cons"]} == {None}
    details = [json.loads(p.read_text(encoding="utf-8")) for p in (data / "loc").rglob("*.json")]
    options = [o for d in details for o in d["tariff_options"] if o["state"] == "priced"]
    ranged = [o for o in options if " to " in o["text"]]
    assert ranged and all(
        o["varies"] == "Price depends on conditions the feed does not give." for o in ranged
    )

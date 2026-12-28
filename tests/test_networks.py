"""The pages on what each network charges (pipeline/networks.py, ADR 0042)."""

import json
import re
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from test_documents import loads_nothing_else, parse

from pipeline import networks, run, seo
from pipeline.networks import SPEEDS, NetworksError, SpeedPrices, Week, cheapest_time, site_span
from pipeline.pricing import map_price_gap, map_price_span, vat_words
from pipeline.project import SITE_URL
from pipeline.registry import load_registry
from schema.published import (
    ConnectorSummary,
    Manifest,
    MapFeature,
    MapLayer,
    OperatorEntry,
    SentCopyNote,
)

SLOW, RAPID, ULTRA = SPEEDS
NOW = datetime(2026, 12, 28, 4, 30, tzinfo=UTC)
NOTES = sorted(networks.notes())


def connector(kw=50.0, low=60.0, ppk=60.0, price="priced", **more) -> ConnectorSummary:
    return ConnectorSummary(
        std="CHADEMO", kw=kw, cur="dc", price=price, low=low, ppk=ppk, out=False, **more
    )


def feature(number: int, *cons: ConnectorSummary, op="osprey", **more) -> MapFeature:
    return MapFeature.model_validate(
        {
            "geometry": {"coordinates": [-1.0, 52.0]},
            "properties": {
                "id": f"{op}:GB:XXX:{number}",
                "key": f"{number:016x}",
                "op": op,
                "name": f"Site {number}",
                "plugs": ["CHADEMO"],
                "evses": 1,
                "price": "priced",
                "pt": "",
                "cons": [c.model_dump() for c in cons],
                **more,
            },
        }
    )


def entry(name="Osprey Charging", **more) -> OperatorEntry:
    return OperatorEntry(
        name=name,
        fetched_at=NOW,
        mode="live",
        complete=True,
        mapped=1,
        not_mapped=0,
        not_mapped_ids=[],
        tariffs=1,
        attribution="Contains data.",
        licence="OGL-3.0",
        **more,
    )


def read(features: list[MapFeature], **entries: OperatorEntry) -> dict[str, networks.Network]:
    manifest = Manifest(generated_at=NOW, operators=entries, files=[])
    layer = MapLayer(generated_at=NOW, attribution=[], licence_note="", features=features)
    return networks.read_networks(manifest, layer, load_registry())


# Prices ------------------------------------------------------------------------------------


def test_prices_are_worded_in_pence():
    assert map_price_span(84.0, 84.0) == "84p"
    assert map_price_span(26.0, 97.0) == "26p to 97p"
    assert map_price_span(32.5, 32.5, vat_added=True) == "32.5p*"
    assert [map_price_gap(a, 79.0) for a in (84.0, 74.0, 79.0)] == [
        "5p more",
        "5p less",
        "the same",
    ]
    assert vat_words(True) == "including VAT*" and vat_words(False) == "including VAT"


def test_a_site_has_the_lowest_and_highest_price_of_its_connectors_of_one_speed():
    cons = [connector(7.4, 45, 55), connector(50, 60, 79), connector(120, 70, 75)]
    assert site_span(cons, SLOW) == (45, 55)
    assert site_span(cons, RAPID) == (60, 79)
    assert site_span(cons, ULTRA) is None
    assert site_span(cons) == (45, 79)


def test_a_price_without_vat_is_never_compared():
    # ppk is null when the feed states no VAT (schema/published.py).
    prices = networks.speed_prices([feature(1, connector(low=49.2, ppk=None, lvat=False))], RAPID)
    assert prices == SpeedPrices(sites=1, spans=(), free=0, vat_not_stated=1)
    assert prices.typical is None


def test_only_confirmed_free_sites_are_called_free():
    free = feature(1, connector(price="free", low=None, ppk=None))
    unknown = feature(2, connector(price="unknown", low=None, ppk=None))
    found = read([free, unknown], osprey=entry())["osprey"]
    assert found.prices[RAPID].free == 1
    assert networks._price_cell(found, found.prices[RAPID]) == "free at 1 site"
    only = read([unknown], osprey=entry())["osprey"]
    assert networks._price_cell(only, only.prices[RAPID]) == "unknown"
    assert networks._price_cell(only, only.prices[SLOW]) == "none"


def test_the_typical_price_is_one_a_site_charges():
    assert SpeedPrices(4, ((40, 40), (50, 50), (60, 70), (90, 90)), 0, 0).typical == (50, 50)
    assert SpeedPrices(3, ((26, 97), (30, 74), (35, 78)), 0, 0).typical == (30, 78)


def test_a_few_known_prices_are_not_called_typical():
    known, unknown = connector(), connector(price="unknown", low=None, ppk=None)
    features = [feature(1, known), *(feature(n, unknown) for n in range(2, 5))]
    found = read(features, osprey=entry())["osprey"]
    assert found.prices[RAPID].typical is None
    assert networks._price_cell(found, found.prices[RAPID]) == "mostly unknown"


def test_networks_are_compared_only_with_enough_sites_and_never_from_a_sent_copy():
    copy = SentCopyNote(received=NOW.date(), made_at=NOW, channel="email", note="", files_url="")
    features = [
        *(feature(n, connector(), op="osprey") for n in range(networks.MIN_SITES)),
        *(feature(n, connector(), op="tesla") for n in range(networks.MIN_SITES - 1)),
        *(feature(n, connector(), op="zest") for n in range(networks.MIN_SITES)),
    ]
    found = read(features, osprey=entry(), tesla=entry("Tesla"), zest=entry("Zest", sent_copy=copy))
    assert networks.compared(found, RAPID) == {"osprey": (60, 60)}
    assert networks._read(found["zest"]) == "Copy it sent, made 28 December 2026"
    assert networks._read(found["osprey"]) == "28 December 2026"


def test_hidden_locations_are_left_out_and_counted():
    features = [
        feature(1, connector()),
        feature(2, connector(), priv="Private Use Only"),
        feature(3, connector(), taxi=True),
    ]
    found = read(features, osprey=entry())["osprey"]
    assert [f.properties.name for f in found.features] == ["Site 1"] and found.hidden == 2


# Time of day -------------------------------------------------------------------------------


def every_day(*prices: tuple[int, float]) -> Week:
    return Week(tuple((day * 1440 + minute, price) for day in range(7) for minute, price in prices))


@pytest.mark.parametrize(
    ("week", "words"),
    [
        (every_day((0, 31), (480, 78), (1380, 31)), "23:00 to 08:00"),
        (every_day((0, 40), (240, 31), (480, 78)), "04:00 to 08:00"),
        (every_day((0, 78), (240, 31), (480, 78), (720, 31), (840, 78)), None),
        (Week(((0, 50), (5 * 1440, 40))), "depends on the day"),
        (Week(((0, 50),)), "all day"),
    ],
)
def test_the_cheapest_time_is_given_in_words(week, words):
    assert cheapest_time(week) == (words or "04:00 to 08:00, 12:00 to 14:00")


def test_a_site_at_one_price_all_week_counts_in_the_prices_by_time_of_day():
    rows = networks.day_rows([every_day((0, 30), (480, 80))], [58])
    assert [(r.start, r.middle, r.lowest, r.highest) for r in rows] == [
        (0, 30, 30, 58),
        (480, 58, 58, 80),
    ]


def test_a_site_whose_price_is_not_known_at_every_time_has_no_week():
    bands = [(0, 40.0, True, "40p", 40.0), (480, 60.0, True, "60p", None)]
    timed = connector(sch="0123456789")
    assert networks.site_week([timed], {"0123456789": bands}) is None
    assert networks.site_week([connector()], {}) is None
    known = [(0, 40.0, True, "40p", 40.0), (480, 60.0, True, "60p", 60.0)]
    # A socket at a fixed price sets the site's price while it is the dearer one.
    week = networks.site_week([timed, connector(low=50, ppk=50)], {"0123456789": known})
    assert week == Week(((0, 50.0), (480, 60.0)))


# Pages from the fixtures --------------------------------------------------------------------


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("networks")
    assert run.main(["--fixtures", "--publish", str(out)]) == 0
    paths = networks.write(out, load_registry())
    return out, {path.parent.relative_to(out).as_posix(): path.read_text("utf-8") for path in paths}


def test_there_is_one_page_for_each_network_with_notes_and_one_for_all(built):
    _, pages = built
    assert set(pages) == {"networks"} | {f"networks/{networks.slug(i)}" for i in NOTES}


def test_the_comparison_lists_every_network_on_the_map(built):
    out, pages = built
    manifest = json.loads((out / "data" / "manifest.json").read_text(encoding="utf-8"))
    shown = networks.read_networks(
        Manifest.model_validate(manifest),
        MapLayer.model_validate_json((out / "data" / "locations.geojson").read_bytes()),
        load_registry(),
    )
    text = " ".join(parse(pages["networks"]).text)
    for network in shown.values():
        assert network.name in text
    for operator_id in NOTES:
        assert f'href="{networks.slug(operator_id)}/"' in pages["networks"]


def test_every_page_has_its_own_address_description_and_no_scripts(built):
    _, pages = built
    descriptions = set()
    for folder, page in pages.items():
        assert f'<link rel="canonical" href="{SITE_URL}{folder}/">' in page
        described = re.search(r'<meta name="description" content="([^"]+)">', page).group(1)
        assert 50 < len(described) <= seo.DESCRIPTION_LENGTH and not described.endswith("…")
        descriptions.add(described)
        assert loads_nothing_else(page)
        assert not {"script", "img", "iframe"} & set(parse(page).tags)
        assert chr(0x2014) not in page
        assert "How this page is made" in page and "AI" in page
    assert len(descriptions) == len(pages)


def test_links_stay_on_the_site_or_go_to_a_named_source(built):
    out, pages = built
    folders = {f"{folder}/" for folder in pages}
    for folder, page in pages.items():
        for href in parse(page).hrefs:
            parts = urlsplit(href)
            if parts.scheme:
                assert parts.scheme == "https"
                continue
            if not parts.path:
                assert f'id="{parts.fragment}"' in page
                continue
            target = (out / folder / parts.path).resolve().relative_to(out.resolve()).as_posix()
            if target.startswith("networks"):
                assert f"{target}/" in folders
            if parts.query:
                assert target == "." and parse_qs(parts.query).keys() == {"op"}


def test_a_network_page_lists_every_site_the_map_shows(built):
    out, pages = built
    layer = MapLayer.model_validate_json((out / "data" / "locations.geojson").read_bytes())
    for operator_id in NOTES:
        shown = [f for f in layer.features if f.properties.op == operator_id]
        page = pages[f"networks/{networks.slug(operator_id)}"]
        table = page[page.index('class="sites"') :]
        assert table.count("#16/") == len(shown) > 0


def test_names_from_a_feed_are_shown_as_text(built):
    out, _ = built
    layer = MapLayer.model_validate_json((out / "data" / "locations.geojson").read_bytes())
    chosen = next(f for f in layer.features if f.properties.op == "osprey")
    path = out / "data" / "loc" / chosen.properties.key[:2] / f"{chosen.properties.key}.json"
    before = path.read_bytes()
    detail = json.loads(before)
    detail["location"]["name"] = "<script>alert(1)</script>"
    path.write_text(json.dumps(detail), encoding="utf-8")
    try:
        page = networks.outputs(out, load_registry())[out / "networks" / "osprey" / "index.html"]
    finally:
        path.write_bytes(before)
    assert "<script" not in page and "&lt;script&gt;alert(1)" in page


def test_without_map_files_there_are_no_pages(tmp_path):
    assert networks.write(tmp_path, load_registry()) == []


# The notes ----------------------------------------------------------------------------------


@pytest.mark.parametrize("operator_id", NOTES)
def test_notes_are_for_a_network_that_is_switched_on(operator_id):
    operator = load_registry()[operator_id]
    markdown = networks.notes()[operator_id]
    assert operator.enabled
    assert markdown.startswith(f"# {operator.display_name}\n")
    assert chr(0x2014) not in markdown


def test_notes_for_an_unknown_operator_or_under_another_name_are_refused(built, monkeypatch):
    out, _ = built
    monkeypatch.setattr(networks, "notes", lambda: {"no_such_network": "# None\n\nText."})
    with pytest.raises(NetworksError, match="no_such_network"):
        networks.outputs(out, load_registry())
    monkeypatch.setattr(networks, "notes", lambda: {"osprey": "# Another name\n\nText."})
    with pytest.raises(NetworksError, match="Another name"):
        networks.outputs(out, load_registry())

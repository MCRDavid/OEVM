"""The pages on charging in a council area (pipeline/council_areas.py, ADR 0047)."""

import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from test_documents import loads_nothing_else, parse

from pipeline import council_areas, dft, run, seo
from pipeline.council_areas import CouncilAreasError, district, match
from pipeline.project import SITE_URL
from pipeline.registry import ROOT, load_registry

NOTES = sorted(council_areas.notes())
AREAS = {area.slug: area for area in council_areas.read_areas(council_areas.notes())}
# A point well inside each area, and one in the next council area.
INSIDE = {
    "birmingham": ((-1.898, 52.480), (-1.780, 52.413)),  # Solihull
    "cardiff": ((-3.179, 51.482), (-3.175, 51.436)),  # Penarth
    "glasgow": ((-4.251, 55.861), (-4.424, 55.846)),  # Paisley
    "leeds": ((-1.549, 53.800), (-1.752, 53.794)),  # Bradford
}


# Areas --------------------------------------------------------------------------------------


def test_every_area_with_notes_has_a_boundary_and_a_point_to_check_it():
    assert set(AREAS) == set(NOTES) == set(INSIDE)
    held = json.loads(council_areas.BOUNDARIES.read_text(encoding="utf-8"))
    assert {area.code for area in AREAS.values()} == set(held["areas"])


@pytest.mark.parametrize("name", NOTES)
def test_a_boundary_holds_its_own_city_and_not_the_next_place(name):
    own, next_door = INSIDE[name]
    assert AREAS[name].holds(*own) and not AREAS[name].holds(*next_door)


@pytest.mark.parametrize("name", NOTES)
def test_dft_counts_every_area_under_the_same_code_and_name(name):
    statistics = dft.load(dft.COMMITTED)
    for key in (dft.CHARGERS, dft.RAPID_CHARGERS):
        assert council_areas._official(statistics, AREAS[name], key) > 0


def test_a_notes_file_is_matched_to_one_area():
    names = {"1": "Glasgow City", "2": "Newcastle upon Tyne", "3": "Newcastle-under-Lyme"}
    assert match("glasgow", names) == "1" and match("newcastle-upon-tyne", names) == "2"
    for stem in ("newcastle", "atlantis"):
        with pytest.raises(CouncilAreasError, match=stem):
            match(stem, names)


def test_the_boundaries_file_is_made_from_ons_geojson():
    ring = [[-1.1234567, 52.0], [-1.0, 52.0], [-1.0, 53.0], [-1.1234567, 52.0]]

    def feature(code, name, kind, coordinates):
        return {
            "properties": {"LAD26CD": code, "LAD26NM": name, "LAD26NMW": " "},
            "geometry": {"type": kind, "coordinates": coordinates},
        }

    geojson = {
        "features": [
            feature("E1", "Leeds", "Polygon", [ring]),
            feature("E2", "Bradford", "Polygon", [ring]),
            feature("W1", "Cardiff", "MultiPolygon", [[ring], [ring]]),
        ]
    }
    made = council_areas.boundaries(geojson, ["leeds", "cardiff"], date(2026, 12, 29))
    assert set(made["areas"]) == {"E1", "W1"}
    assert made["areas"]["E1"]["polygons"][0][0][0] == [-1.12346, 52.0]
    assert len(made["areas"]["W1"]["polygons"]) == 2
    assert "Office for National Statistics" in made["credit"]


@pytest.mark.parametrize(
    ("postcode", "found"),
    [
        ("LS1 4AP", "LS1"),
        ("ls260ae", "LS26"),
        ("WC2N 5DU", "WC2N"),
        ("G5", "G5"),
        ("N/A", "Not given"),
        ("unknown", "Not given"),
        (None, "Not given"),
    ],
)
def test_postcode_districts(postcode, found):
    assert district(postcode) == found


# Pages from the fixtures, with some sites moved into the areas --------------------------------


def move(data: Path, places: dict[str, tuple[float, float]]) -> None:
    """Put the first sites of these networks at other coordinates in the map files."""
    path = data / "locations.geojson"
    layer = json.loads(path.read_bytes())
    for operator_id, point in places.items():
        for feature in layer["features"]:
            if feature["properties"]["op"] == operator_id:
                feature["geometry"]["coordinates"] = list(point)
    path.write_text(json.dumps(layer), encoding="utf-8")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("areas")
    assert run.main(["--fixtures", "--publish", str(out)]) == 0
    leeds, bradford = INSIDE["leeds"]
    move(out / "data", {"osprey": leeds, "tesla": leeds, "pod": leeds, "lidl": bradford})
    move(out / "data", {"zest": leeds, "ionity": INSIDE["glasgow"][0]})
    paths = council_areas.write(out, load_registry())
    return out, {path.parent.relative_to(out).as_posix(): path.read_text("utf-8") for path in paths}


def words(page: str) -> str:
    return " ".join(" ".join(parse(page).text).split())


def leeds_sites(out: Path) -> list[dict]:
    layer = json.loads((out / "data" / "locations.geojson").read_bytes())
    return [
        f["properties"]
        for f in layer["features"]
        if AREAS["leeds"].holds(*f["geometry"]["coordinates"])
        and not f["properties"]["priv"]
        and not f["properties"]["taxi"]
    ]


def details(out: Path, site: dict) -> dict:
    key = site["key"]
    return json.loads((out / "data" / "loc" / key[:2] / f"{key}.json").read_bytes())


def test_only_areas_with_chargers_have_a_page(built):
    _, pages = built
    assert {"areas", "areas/leeds", "areas/glasgow"} <= set(pages)
    assert set(pages) <= {"areas"} | {f"areas/{name}" for name in NOTES}
    for folder in set(pages) - {"areas"}:
        assert f'href="{folder.removeprefix("areas/")}/"' in pages["areas"]


def test_a_page_counts_the_chargers_inside_the_boundary(built):
    out, pages = built
    sites = leeds_sites(out)
    statuses = [e["status"] for s in sites for e in details(out, s)["location"]["evses"]]
    there = sum(status not in ("planned", "removed") for status in statuses)
    text = words(pages["areas/leeds"])
    assert f"shows {there:,} public chargers in Leeds" in text
    for name in ("Osprey Charging", "Tesla", "Pod", "Zest"):
        assert name in text
    assert "Lidl" not in text


def test_planned_and_removed_chargers_are_left_out(built):
    out, _ = built
    site = next(s for s in leeds_sites(out) if s["op"] == "tesla")
    path = out / "data" / "loc" / site["key"][:2] / f"{site['key']}.json"
    before = path.read_bytes()

    def count() -> int:
        page = council_areas.outputs(out, load_registry())[out / "areas" / "leeds" / "index.html"]
        return int(re.search(r"shows ([\d,]+) public chargers", words(page))[1].replace(",", ""))

    total = count()
    detail = json.loads(before)
    for evse in detail["location"]["evses"]:
        evse["status"] = "removed"
    path.write_text(json.dumps(detail), encoding="utf-8")
    try:
        assert count() == total - len(detail["location"]["evses"])
    finally:
        path.write_bytes(before)


def test_dft_count_is_shown_as_dfts_with_why_it_differs(built):
    _, pages = built
    text = words(pages["areas/leeds"])
    assert "The Department for Transport (DfT) counted 1,135 public chargers in Leeds" in text
    assert "1\N{NO-BREAK SPACE}October\N{NO-BREAK SPACE}2026" in text or "1 October 2026" in text
    assert "Not every network is on this map" in text
    assert "does not show which areas have more chargers" in text
    assert "reported operational at 00:00 on the reporting date" in text
    assert "Zapmap" in text


def test_a_count_above_dfts_is_said_plainly(built, monkeypatch):
    out, _ = built
    monkeypatch.setattr(council_areas, "_official", lambda *_: 1.0)
    page = council_areas.outputs(out, load_registry())[out / "areas" / "leeds" / "index.html"]
    assert "which is more than that number" in words(page)
    monkeypatch.setattr(council_areas, "_official", lambda *_: None)
    page = council_areas.outputs(out, load_registry())[out / "areas" / "leeds" / "index.html"]
    assert "How complete this is" in page and "counted" not in words(page).split("Networks in")[0]


def test_a_copy_an_operator_sent_is_said_to_be_one(built):
    _, pages = built
    text = words(pages["areas/leeds"])
    assert "The data for Zest comes from a copy it sent" in text
    assert "Copy it sent, made" in text


def test_areas_are_listed_by_name_and_never_ranked(built):
    _, pages = built
    names = [council_areas.notes()[n].splitlines()[0].removeprefix("# ") for n in NOTES]
    listed = re.findall(r'<td><a href="[a-z-]+/">([^<]+)</a>', pages["areas"])
    assert listed == sorted(listed) and set(listed) <= set(names)
    for page in pages.values():
        assert not re.search(r"\b(best|worst|most chargers|ranked|league)\b", words(page))


def test_sites_of_50_kw_or_more_are_all_listed(built):
    out, pages = built
    page = pages["areas/leeds"]
    table = page[page.index('class="sites"') :]
    rapid = 0
    for site in leeds_sites(out):
        powers = [
            max((c["max_kw"] or 0 for c in e["connectors"]), default=0)
            for e in details(out, site)["location"]["evses"]
            if e["status"] not in ("planned", "removed")
        ]
        rapid += any(kw >= 50 for kw in powers)
    assert table.count("#16/") == rapid > 0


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
        assert "Source: Office for National Statistics licensed under the" in words(page)
        assert "AI" in page
    assert len(descriptions) == len(pages)


def test_links_stay_on_the_site_or_go_to_a_named_source(built):
    out, pages = built
    folders = {f"{folder}/" for folder in pages}
    for folder, page in pages.items():
        for href in parse(page).hrefs:
            parts = urlsplit(href)
            if parts.scheme:
                assert parts.scheme == "https"
            elif not parts.path:
                assert f'id="{parts.fragment}"' in page
            else:
                target = (out / folder / parts.path).resolve().relative_to(out.resolve())
                if target.parts[:1] == ("areas",):
                    assert f"{target.as_posix()}/" in folders


def test_names_from_a_feed_are_shown_as_text(built):
    out, _ = built
    site = next(s for s in leeds_sites(out) if s["op"] == "osprey")
    path = out / "data" / "loc" / site["key"][:2] / f"{site['key']}.json"
    before = path.read_bytes()
    detail = json.loads(before)
    detail["location"]["name"] = "<script>alert(1)</script>"
    path.write_text(json.dumps(detail), encoding="utf-8")
    try:
        page = council_areas.outputs(out, load_registry())[out / "areas" / "leeds" / "index.html"]
    finally:
        path.write_bytes(before)
    assert "<script" not in page and "&lt;script&gt;alert(1)" in page


def test_without_map_files_there_are_no_pages(tmp_path):
    assert council_areas.write(tmp_path, load_registry()) == []


# The notes and credits ------------------------------------------------------------------------


@pytest.mark.parametrize("name", NOTES)
def test_notes_have_no_dashes_and_are_titled_as_their_file(name):
    markdown = council_areas.notes()[name]
    assert council_areas.slug(markdown.splitlines()[0].removeprefix("# ")) == name
    assert chr(0x2014) not in markdown


def test_the_boundaries_have_a_row_in_the_data_licences():
    text = (ROOT / "DATA_LICENCES.md").read_text(encoding="utf-8")
    assert "pipeline/data/council-areas.json" in text and "EVCI0102" in text

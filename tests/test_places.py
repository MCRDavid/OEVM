"""The search box's list of places (ADR 0044, no network)."""

import json
import zipfile
from datetime import date

import pytest

from pipeline import places
from pipeline.geography import UK_LATITUDE, UK_LONGITUDE
from pipeline.registry import ROOT

HEADER = (
    "ID,NAMES_URI,NAME1,NAME1_LANG,NAME2,NAME2_LANG,TYPE,LOCAL_TYPE,GEOMETRY_X,GEOMETRY_Y,LEAST_DETAIL_VIEW_RES,"
    "POPULATED_PLACE,DISTRICT_BOROUGH,COUNTY_UNITARY,REGION,COUNTRY"
)
NAMES = """\
1,u,York,,,,populatedPlace,City,460250,451900,25000,,,York,Yorkshire and the Humber,England
2,u,Caerdydd,cym,Cardiff,eng,populatedPlace,City,318300,176500,25000,,,Caerdydd - Cardiff,Wales,Wales
3,u,Heworth,,,,populatedPlace,Suburban Area,461500,452500,25000,York,,York,Yorkshire,England
4,u,Tiny End,,,,populatedPlace,Hamlet,461500,452500,25000,,,York,Yorkshire,England
5,u,Little Stead,,,,populatedPlace,Other Settlement,461500,452500,25000,,,York,Yorkshire,England
6,u,Croydon,,,,populatedPlace,Other Settlement,532300,165500,60000,,Croydon,Greater London,London,England
7,u,A1036,,,,transportNetwork,Numbered Road,461500,452500,25000,,,York,Yorkshire,England
"""
CODES = """\
"YO1 7HH",10,460300,452200,"E92000001","","","","",""
"YO1 7HJ",10,460400,452300,"E92000001","","","","",""
"YO1 9AA",10,460500,451600,"E92000001","","","","",""
"YO1 0ZZ",90,0,0,"E92000001","","","","",""
"""
IRISH = {
    "features": [
        {"properties": {"PLACENAME": name}, "geometry": {"coordinates": [-7.3231, 54.9949]}}
        for name in ("LONDONDERRY", "MCGREGOR'S CORNER ", "SIX ROAD END")
    ]
}


def test_grid_points_become_latitude_and_longitude():
    # The worked example in Ordnance Survey's guide, moved to WGS 84.
    assert places.wgs84(651409.903, 313177.270) == pytest.approx((52.657978, 1.716052), abs=2e-6)


def test_the_file_is_made_from_the_three_sources(tmp_path):
    codes, names, irish = tmp_path / "c.zip", tmp_path / "n.zip", tmp_path / "ni.geojson"
    with zipfile.ZipFile(codes, "w") as archive:
        archive.writestr("Data/CSV/yo.csv", CODES)
    with zipfile.ZipFile(names, "w") as archive:
        archive.writestr("Doc/OS_Open_Names_Header.csv", "\ufeff" + HEADER)
        archive.writestr("Data/SE64.csv", "\ufeff" + NAMES)
    irish.write_text(json.dumps(IRISH), encoding="utf-8")
    out = tmp_path / "places.json"
    args = ["--code-point", str(codes), "--open-names", str(names), "--out", str(out)]
    args += ["--northern-ireland", str(irish), "--checked", "2026-12-29"]
    assert places.main(args) == 0
    made = json.loads(out.read_text(encoding="utf-8"))
    assert made["checked"] == "2026-12-29"
    # A postcode with no position is left out, and no whole postcode is kept.
    assert {k: sorted(v) for k, v in made["postcodes"].items()} == {"YO1": ["", "7", "9"]}
    assert made["postcodes"]["YO1"]["7"] == pytest.approx([53.962, -1.081, 14], abs=0.002)
    # Hamlets, settlements as small and roads are left out; a name in English comes first, the other after it.
    assert [(area, p[0], p[1], *p[4:]) for area, ps in made["places"].items() for p in ps] == [
        ("Greater London", "Croydon", 1),
        ("Northern Ireland", "Londonderry", 0, "Derry"),
        ("Northern Ireland", "McGregor's Corner", 1),
        ("Northern Ireland", "Six Road End", 1),
        ("Wales", "Cardiff", 0, "Caerdydd"),
        ("York", "Heworth", 2),
        ("Yorkshire and the Humber", "York", 0),
    ]


def test_the_map_starts_further_out_for_a_wider_area():
    assert [places.zoom_for(m) for m in (0, 500, 3_000, 20_000, 90_000)] == [14, 14, 12, 9, 8]


def test_the_committed_file_is_in_the_uk_and_small_enough_to_load():
    text = places.OUT.read_text(encoding="utf-8")
    made = json.loads(text)
    date.fromisoformat(made["checked"])
    points = [p[2:4] for ps in made["places"].values() for p in ps]
    points += [p[:2] for sectors in made["postcodes"].values() for p in sectors.values()]
    assert len(made["postcodes"]) > 2_800 and len(points) > 38_000
    for latitude, longitude in points:
        assert UK_LATITUDE[0] <= latitude <= UK_LATITUDE[1]
        assert UK_LONGITUDE[0] <= longitude <= UK_LONGITUDE[1]
    assert all("" in sectors for sectors in made["postcodes"].values())
    assert not any(code.startswith(("BT", "IM", "JE", "GY")) for code in made["postcodes"])
    assert len(text.encode()) < 1_300_000


def test_every_source_is_credited():
    credit = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    licences = (ROOT / "DATA_LICENCES.md").read_text(encoding="utf-8")
    for source in ("OS data", "Royal Mail data", "National Statistics data", "OSNI Open Data"):
        assert source in credit and source in licences

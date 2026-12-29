"""Postcodes and places for the map's search box, from open data (ADR 0044).

    uv run python -m pipeline.places --code-point codepo_gb.zip --open-names opname_csv_gb.zip \\
        --northern-ireland ni.geojson --checked 2026-12-29

writes site/assets/places.json. It is run by hand when the sources are updated, never in a
workflow: the file is committed, so the site build needs no outside service.

- Ordnance Survey's Code-Point Open: the position of every postcode in Great Britain. The
  file keeps one point for each postcode sector ("YO1 7") and district ("YO1"), not each
  postcode, so that one small file holds them all and the page never has to ask a server
  about the postcode someone typed.
- Ordnance Survey's OS Open Names: cities, towns, villages and suburbs of Great Britain,
  each with the area it is in. Hamlets are left out to keep the file small.
  Its "Other Settlement" is both hamlets and places as big as Croydon or Leith, so the
  ones it shows on maps as small in scale as a town's are kept, as towns.
- OSNI Open Data, Gazetteer, Place Names: towns and villages of Northern Ireland. Its
  postcodes are not open data, so there are none.

The sources, versions and licences are in DATA_LICENCES.md. Nothing here is added to a
charger's record or moves a charger.
"""

import argparse
import csv
import io
import json
import math
import re
import sys
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Iterator
from datetime import date
from pathlib import Path
from statistics import fmean

from pipeline.registry import ROOT

OUT = ROOT / "site" / "assets" / "places.json"
# What each kind of place is called in the file, most important first; the order decides
# which of two places with the same name is offered first (site/assets/js/places.js).
KINDS = {"City": 0, "Town": 1, "Suburban Area": 2, "Village": 3}
# LEAST_DETAIL_VIEW_RES of a large "Other Settlement"; the hamlet-sized ones have 25000.
LARGE = 60000
# Code-Point Open's positional quality 90 means it has no position.
NO_POSITION = "90"
NORTHERN_IRELAND = "Northern Ireland"
# The gazetteer does not say which places are cities.
NI_CITIES = {"Armagh", "Bangor", "Belfast", "Lisburn", "Londonderry", "Newry"}
# Another name in common use for a place that a source gives only one name for.
ALSO_KNOWN_AS = {(NORTHERN_IRELAND, "Londonderry"): "Derry"}
# How far out the map starts for a postcode area, from its size (zoom_for).
ZOOMS = (8, 14)


def wgs84(easting: float, northing: float) -> tuple[float, float]:
    """Latitude and longitude (WGS 84) of a British National Grid point, to a few metres.

    The inverse projection and the seven-parameter change of datum are the ones in
    Ordnance Survey's "A guide to coordinate systems in Great Britain".
    """
    a, b = 6377563.396, 6356256.909  # Airy 1830
    f0, lat0, lon0, n0, e0 = 0.9996012717, math.radians(49), math.radians(-2), -100000, 400000
    e2 = 1 - (b * b) / (a * a)
    n = (a - b) / (a + b)

    def meridian(lat: float) -> float:
        d, s = lat - lat0, lat + lat0
        return (b * f0) * (
            (1 + n + 5 / 4 * n**2 + 5 / 4 * n**3) * d
            - (3 * n + 3 * n**2 + 21 / 8 * n**3) * math.sin(d) * math.cos(s)
            + (15 / 8 * n**2 + 15 / 8 * n**3) * math.sin(2 * d) * math.cos(2 * s)
            - 35 / 24 * n**3 * math.sin(3 * d) * math.cos(3 * s)
        )

    lat = lat0
    while abs(gap := northing - n0 - meridian(lat)) >= 1e-5:
        lat += gap / (a * f0)
    sin, cos, tan = math.sin(lat), math.cos(lat), math.tan(lat)
    nu = a * f0 / math.sqrt(1 - e2 * sin**2)
    rho = a * f0 * (1 - e2) * (1 - e2 * sin**2) ** -1.5
    eta2 = nu / rho - 1
    de = easting - e0
    lat -= (
        tan / (2 * rho * nu) * de**2
        - tan / (24 * rho * nu**3) * (5 + 3 * tan**2 + eta2 - 9 * tan**2 * eta2) * de**4
        + tan / (720 * rho * nu**5) * (61 + 90 * tan**2 + 45 * tan**4) * de**6
    )
    lon = lon0 + (
        de / (cos * nu)
        - (nu / rho + 2 * tan**2) / (6 * cos * nu**3) * de**3
        + (5 + 28 * tan**2 + 24 * tan**4) / (120 * cos * nu**5) * de**5
    )
    # To cartesian, change of datum (OSGB 36 to WGS 84), and back on the WGS 84 ellipsoid.
    nu = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
    x = nu * math.cos(lat) * math.cos(lon)
    y = nu * math.cos(lat) * math.sin(lon)
    z = nu * (1 - e2) * math.sin(lat)
    scale = 1 - 20.4894e-6
    rx, ry, rz = (math.radians(s / 3600) for s in (0.1502, 0.2470, 0.8421))
    x, y, z = (
        446.448 + scale * x - rz * y + ry * z,
        -125.157 + rz * x + scale * y - rx * z,
        542.060 - ry * x + rx * y + scale * z,
    )
    a, b = 6378137.0, 6356752.3142
    e2 = 1 - (b * b) / (a * a)
    p = math.hypot(x, y)
    lat = math.atan2(z, p * (1 - e2))
    for _ in range(6):
        nu = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        lat = math.atan2(z + e2 * nu * math.sin(lat), p)
    return math.degrees(lat), math.degrees(math.atan2(y, x))


def zoom_for(metres: float) -> int:
    """The map zoom at which an area reaching this far from its middle fills a phone screen."""
    low, high = ZOOMS
    # A screen about 400 pixels wide shows about 35,000 km at zoom 0 at UK latitudes.
    return max(low, min(high, math.floor(math.log2(17_500_000 / max(metres, 1)))))


def _point(eastings_northings: list[tuple[int, int]]) -> list[float]:
    # The middle of some postcodes, and the zoom that shows nine in ten of them.
    e, n = (fmean(axis) for axis in zip(*eastings_northings, strict=True))
    away = sorted(math.hypot(x - e, y - n) for x, y in eastings_northings)
    lat, lon = wgs84(e, n)
    return [round(lat, 3), round(lon, 3), zoom_for(away[int(len(away) * 0.9)])]


def postcodes(rows: Iterable[list[str]]) -> dict[str, dict[str, list[float]]]:
    """Each postcode district's point under "" and each of its sectors' under its digit."""
    sectors: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
    for row in rows:
        code, quality = row[0].replace(" ", ""), row[1]
        if quality != NO_POSITION:
            sectors[code[:-3], code[-3]].append((int(row[2]), int(row[3])))
    districts: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for (district, _), points in sectors.items():
        districts[district] += points
    found = {district: {"": _point(points)} for district, points in sorted(districts.items())}
    for (district, sector), points in sorted(sectors.items()):
        found[district][sector] = _point(points)
    return found


def _area(row: dict[str, str]) -> str:
    # Where a place is, to tell it from others of its name: the town a suburb is part of,
    # else the district in a metropolitan county or London, else the county or council area.
    name = row["NAME1"]
    county = row["COUNTY_UNITARY"].split(" - ")[-1]  # "Caerdydd - Cardiff"
    district = row["DISTRICT_BOROUGH"].split(" - ")[-1]
    for area in (row["POPULATED_PLACE"], county, district, row["REGION"], row["COUNTRY"]):
        if area and area not in (name, f"City of {name}"):
            return area
    return row["COUNTRY"]


def _kind(row: dict[str, str]) -> int | None:
    if row["LOCAL_TYPE"] == "Other Settlement" and int(row["LEAST_DETAIL_VIEW_RES"]) >= LARGE:
        return KINDS["Town"]
    return KINDS.get(row["LOCAL_TYPE"])


def british_places(rows: Iterable[dict[str, str]]) -> Iterator[tuple[str, list]]:
    for row in rows:
        if row["TYPE"] != "populatedPlace" or (kind := _kind(row)) is None:
            continue
        name, other = row["NAME1"], row["NAME2"]
        if row["NAME1_LANG"] in ("cym", "gla") and other:
            name, other = other, name
        lat, lon = wgs84(float(row["GEOMETRY_X"]), float(row["GEOMETRY_Y"]))
        place = [name, kind, round(lat, 3), round(lon, 3)]
        yield _area({**row, "NAME1": name}), [*place, other] if other else place


def _title(name: str) -> str:
    # "SIX ROAD END" is "Six Road End", "MCGREGOR'S CORNER" "McGregor's Corner".
    words = re.sub(r"[^\W\d_]+(?:'[^\W\d_]+)?", lambda m: m.group().capitalize(), name)
    return re.sub(r"\bMc([a-z])", lambda m: "Mc" + m.group(1).upper(), words)


def irish_places(geojson: dict) -> Iterator[tuple[str, list]]:
    for feature in geojson["features"]:
        lon, lat = feature["geometry"]["coordinates"]
        name = _title(feature["properties"]["PLACENAME"].strip())
        place = [name, 0 if name in NI_CITIES else 1, round(lat, 3), round(lon, 3)]
        other = ALSO_KNOWN_AS.get((NORTHERN_IRELAND, name))
        yield NORTHERN_IRELAND, [*place, other] if other else place


def grouped(places: Iterable[tuple[str, list]]) -> dict[str, list[list]]:
    """Places by the area they are in, both in order, without exact repeats."""
    areas: dict[str, list[list]] = defaultdict(list)
    for area, place in places:
        if place not in areas[area]:
            areas[area].append(place)
    return {area: sorted(areas[area]) for area in sorted(areas)}


def _members(path: Path, suffix: str = ".csv", folder: str = "Data/") -> Iterator[io.TextIOWrapper]:
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if name.startswith(folder) and name.endswith(suffix):
                with archive.open(name) as member:
                    yield io.TextIOWrapper(member, encoding="utf-8-sig", newline="")


def read_code_point(path: Path) -> Iterator[list[str]]:
    for text in _members(path):
        yield from csv.reader(text)


def read_open_names(path: Path) -> Iterator[dict[str, str]]:
    with zipfile.ZipFile(path) as archive:
        header = archive.read("Doc/OS_Open_Names_Header.csv").decode("utf-8-sig")
    names = next(csv.reader([header]))
    for text in _members(path):
        for row in csv.reader(text):
            yield dict(zip(names, row, strict=True))


def render(checked: date, codes: dict, areas: dict[str, list[list]]) -> str:
    """The file, with one line for each postcode district and each area, so changes show."""

    def lines(items: dict) -> str:
        dump = {"ensure_ascii": False, "separators": (",", ":")}
        return ",\n".join(f"{json.dumps(k, ensure_ascii=False)}:{json.dumps(v, **dump)}"
                          for k, v in items.items())  # fmt: skip

    return (
        f'{{"checked":"{checked.isoformat()}",\n"postcodes":{{\n{lines(codes)}\n}},\n'
        f'"places":{{\n{lines(areas)}\n}}}}\n'
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--code-point", type=Path, required=True)
    parser.add_argument("--open-names", type=Path, required=True)
    parser.add_argument("--northern-ireland", type=Path, required=True)
    parser.add_argument("--checked", type=date.fromisoformat, required=True)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    codes = postcodes(read_code_point(args.code_point))
    irish = json.loads(args.northern_ireland.read_text(encoding="utf-8"))
    areas = grouped([*british_places(read_open_names(args.open_names)), *irish_places(irish)])
    args.out.write_text(render(args.checked, codes, areas), encoding="utf-8")
    count = sum(len(places) for places in areas.values())
    print(f"wrote {args.out}: {len(codes)} postcode districts, {count} places")
    return 0


if __name__ == "__main__":
    sys.exit(main())

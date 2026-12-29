"""This map's own statistics, one record for each day, kept for good (ADR 0046).

    uv run python -m pipeline.our_statistics --map build \\
        --previous previous/data/our-statistics.json --out build/data/our-statistics.json

The Fetch daily workflow runs this once the map files are written. It counts that day's
chargers for each network and adds the day to every day kept before, from the file the last
run wrote and the committed copy (pipeline/data/our-statistics.json). No day is ever dropped.
The feed health page keeps 30 days and the map files are replaced each day, so what is not
counted here cannot be worked out later.

What is counted:
- Sites are the locations on the map, those it hides unless asked (ADR 0023) included.
- Chargers leave out those whose feed says they are planned or removed, as the findings do.
- A charger's speed is its fastest connector's power, with DfT's names (ADR 0031). Those under
  3 kW, which DfT does not name, are counted as standard.
- Prices are the typical site's, as on the network pages (pipeline/networks.py): only prices
  per kWh including VAT, and hidden locations left out.
"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Literal, NamedTuple

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from pipeline.networks import UK, Speed, speed_prices
from pipeline.registry import ROOT
from schema.published import LocationDetail, Manifest, MapFeature, MapLayer

FILE = "data/our-statistics.json"
COMMITTED = ROOT / "pipeline" / "data" / "our-statistics.json"

SpeedName = Literal["standard", "standard_plus", "rapid", "ultra_rapid", "unknown"]
SPEEDS: dict[SpeedName, Speed] = {
    "standard": Speed("Standard", 0, 8),
    "standard_plus": Speed("Standard plus", 8, 50),
    "rapid": Speed("Rapid", 50, 150),
    "ultra_rapid": Speed("Ultra-rapid", 150, float("inf")),
}
# Statuses (OCPI 2.2.1) of chargers that are not there to use yet or any more.
NOT_COUNTED = ("planned", "removed")

Count = Annotated[int, Field(ge=0)]
Pence = Annotated[float, Field(ge=0)]
# A charger's status and its fastest connector's power in kW.
Charger = tuple[str, float | None]


class StatisticsError(Exception):
    """The day could not be counted, or the days kept before could not be read."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Prices(NamedTuple):
    """A list of four in the file, which keeps it small."""

    # Sites with chargers of this speed, and how many of them have a known price.
    sites: Count
    priced: Count
    # The typical site's lowest and highest price per kWh, in pence including VAT. Null when
    # most sites that are not free have no known price.
    low: Pence | None
    high: Pence | None


class NetworkDay(_Model):
    sites: Count
    chargers: Count = Field(description="Planned and removed ones left out.")
    speeds: dict[SpeedName, Count]
    statuses: dict[str, Count] = Field(description="Every charger, planned and removed too.")
    hidden: Count = Field(
        default=0, description="Of the chargers, those at locations hidden unless asked."
    )
    prices: dict[SpeedName, Prices] = {}
    kept_from_previous: bool = Field(
        default=False, description="The fetch failed, so this is an earlier day's copy."
    )
    sent_copy: bool = Field(default=False, description="A copy the operator sent (ADR 0029).")


class Day(_Model):
    date: date
    made_at: AwareDatetime = Field(description="When that day's map files were made.")
    networks: dict[str, NetworkDay]
    prices: dict[SpeedName, Prices] = Field(
        default={}, description="Over every network's sites, copies operators sent left out."
    )

    def total(self, speeds: Iterable[SpeedName] | None = None) -> int:
        """Chargers of these speeds, or of any."""
        if speeds is None:
            return sum(network.chargers for network in self.networks.values())
        wanted = tuple(speeds)
        return sum(n.speeds.get(name, 0) for n in self.networks.values() for name in wanted)


class OurStatistics(_Model):
    schema_version: Literal[1] = 1
    names: dict[str, str] = Field(description="Each network's newest name, by registry id.")
    days: tuple[Day, ...] = Field(description="Oldest first, one for each date in UK time.")

    def text(self) -> str:
        """The file: JSON with a line for each day, so a new day changes little."""
        names = json.dumps(self.names, ensure_ascii=False, sort_keys=True)
        days = ",\n".join(day.model_dump_json(exclude_defaults=True) for day in self.days)
        version = f'"schema_version": {self.schema_version}'
        return f'{{{version},\n"names": {names},\n"days": [\n{days}\n]}}\n'

    def missing(self) -> list[date]:
        """Dates between the first day and the last with no record."""
        kept = {day.date for day in self.days}
        span = (self.days[-1].date - self.days[0].date).days if self.days else 0
        every = (self.days[0].date + timedelta(days=n) for n in range(span))
        return [day for day in every if day not in kept]


def speed_of(kw: float | None) -> SpeedName:
    return next((name for name, speed in SPEEDS.items() if speed.covers(kw)), "unknown")


def _prices(features: list[MapFeature]) -> dict[SpeedName, Prices]:
    shown = [f for f in features if not (f.properties.priv or f.properties.taxi)]
    found = {}
    for name, speed in SPEEDS.items():
        prices = speed_prices(shown, speed)
        if prices.sites:
            low, high = prices.typical or (None, None)
            found[name] = Prices(sites=prices.sites, priced=len(prices.spans), low=low, high=high)
    return found


def count(
    made_at: AwareDatetime,
    places: Iterable[tuple[MapFeature, list[Charger]]],
    *,
    kept: Iterable[str] = (),
    copies: Iterable[str] = (),
) -> Day:
    """One day's record, from every location on the map with its chargers."""
    kept, copies = set(kept), set(copies)
    features: Mapping[str, list[MapFeature]] = defaultdict(list)
    speeds: Mapping[str, Counter] = defaultdict(Counter)
    statuses: Mapping[str, Counter] = defaultdict(Counter)
    hidden: Counter = Counter()
    for feature, chargers in places:
        network = feature.properties.op
        features[network].append(feature)
        statuses[network].update(status for status, _ in chargers)
        there = [speed_of(kw) for status, kw in chargers if status not in NOT_COUNTED]
        speeds[network].update(there)
        if feature.properties.priv or feature.properties.taxi:
            hidden[network] += len(there)
    networks = {
        network: NetworkDay(
            sites=len(found),
            chargers=speeds[network].total(),
            speeds=dict(sorted(speeds[network].items())),
            statuses=dict(sorted(statuses[network].items())),
            hidden=hidden[network],
            prices=_prices(found),
            kept_from_previous=network in kept,
            sent_copy=network in copies,
        )
        for network, found in sorted(features.items())
    }
    fetched = [f for network, found in features.items() if network not in copies for f in found]
    return Day(
        date=made_at.astimezone(UK).date(),
        made_at=made_at,
        networks=networks,
        prices=_prices(fetched),
    )


def count_map(folder: Path) -> OurStatistics:
    """The record of the day whose map files are in this folder."""
    data = folder / "data"
    try:
        manifest = Manifest.model_validate_json((data / "manifest.json").read_bytes())
        layer = MapLayer.model_validate_json((data / "locations.geojson").read_bytes())
        places = []
        for feature in layer.features:
            key = feature.properties.key
            file = data / "loc" / key[:2] / f"{key}.json"
            location = LocationDetail.model_validate_json(file.read_bytes()).location
            chargers = [
                (
                    evse.status,
                    max((c.max_kw for c in evse.connectors if c.max_kw is not None), default=None),
                )
                for evse in location.evses
            ]
            places.append((feature, chargers))
    except (OSError, ValidationError) as exc:
        raise StatisticsError(f"the map files cannot be counted: {exc}") from exc
    entries = manifest.operators
    day = count(
        layer.generated_at,
        places,
        kept=(i for i, entry in entries.items() if entry.kept_from_previous),
        copies=(i for i, entry in entries.items() if entry.sent_copy),
    )
    return OurStatistics(names={i: entries[i].name for i in day.networks}, days=(day,))


def load(path: Path) -> OurStatistics:
    try:
        return OurStatistics.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise StatisticsError(f"{path} cannot be read: {exc}") from exc


def merge(*parts: OurStatistics) -> OurStatistics:
    """Every day of every part. The last map files made on a date are that date's record."""
    days: dict[date, Day] = {}
    for day in sorted((day for part in parts for day in part.days), key=lambda day: day.made_at):
        days[day.date] = day
    names: dict[str, str] = {}
    for part in sorted(parts, key=lambda part: max((d.made_at for d in part.days), default=None)):
        names |= part.names
    return OurStatistics(names=names, days=tuple(days[day] for day in sorted(days)))


def newest_copy(path: Path) -> OurStatistics:
    """Every day in the build's own file, if it has one, and in the committed copy."""
    return merge(load(COMMITTED), *([load(path)] if path.exists() else []))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.our_statistics", description=__doc__)
    parser.add_argument("--map", type=Path, required=True, help="folder with today's map files")
    parser.add_argument("--previous", type=Path, help="the file the last run wrote, if any")
    parser.add_argument("--out", type=Path, required=True, help="file to write")
    args = parser.parse_args(argv)
    try:
        parts = [load(COMMITTED), count_map(args.map)]
        # A file that is there but cannot be read stops this, so that no shorter history is
        # written in its place: the workflow then carries that file on as it is.
        if args.previous and args.previous.exists():
            parts.append(load(args.previous))
    except StatisticsError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    statistics = merge(*parts)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(statistics.text(), encoding="utf-8")
    newest = statistics.days[-1]
    print(
        f"{len(statistics.days)} days kept, {statistics.days[0].date} to {newest.date}: "
        f"{newest.total():,} chargers on {newest.date}"
    )
    # GitHub keeps each run's files for 30 days, so a day missed since then can be added.
    recent = newest.date - timedelta(days=30)
    if missing := [str(day) for day in statistics.missing() if day >= recent]:
        print(f"::warning::This map's own statistics have no record for {', '.join(missing)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

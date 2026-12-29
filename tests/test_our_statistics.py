"""This map's own statistics, a record a day (pipeline/our_statistics.py, ADR 0046)."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from pipeline import our_statistics, run
from pipeline.our_statistics import (
    COMMITTED,
    OurStatistics,
    StatisticsError,
    count,
    count_map,
    load,
    main,
    merge,
    speed_of,
)
from schema.published import MapFeature

NOW = datetime(2026, 12, 28, 4, 24, tzinfo=UTC)


def place(op="osprey", chargers=(("available", 50.0),), low=60.0, high=70.0, **more):
    cons = [
        {"std": "CHADEMO", "kw": kw, "price": "priced", "low": low, "ppk": high, "out": False}
        for _, kw in chargers
    ]
    properties = {
        "id": f"{op}:GB:OSP:1",
        "key": "0" * 16,
        "op": op,
        "plugs": [],
        "evses": len(chargers),
        "price": "priced",
        "pt": "",
        "cons": cons,
    }
    feature = MapFeature.model_validate(
        {"geometry": {"coordinates": [-1.0, 52.0]}, "properties": properties | more}
    )
    return feature, list(chargers)


def record(made_at=NOW, chargers=1, **names) -> OurStatistics:
    day = count(made_at, [place(chargers=[("available", 50.0)] * chargers)])
    return OurStatistics(names=names or {"osprey": "Osprey"}, days=(day,))


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("build")
    assert run.main(["--fixtures", "--publish", str(out)]) == 0
    return out


@pytest.mark.parametrize(
    ("kw", "speed"),
    [
        (2.3, "standard"),
        (7.4, "standard"),
        (8, "standard_plus"),
        (49.9, "standard_plus"),
        (50, "rapid"),
        (149, "rapid"),
        (150, "ultra_rapid"),
        (None, "unknown"),
    ],
)
def test_speeds_are_split_where_dft_splits_them(kw, speed):
    assert speed_of(kw) == speed


def test_a_day_counts_chargers_and_leaves_out_planned_and_removed_ones():
    chargers = [("available", 7.4), ("planned", 50.0), ("removed", 50.0), ("unknown", None)]
    hidden = place(chargers=[("charging", 150.0)], priv="Staff only")
    day = count(NOW, [place(chargers=chargers), hidden, place("mer_uk")], copies=["mer_uk"])
    osprey = day.networks["osprey"]
    assert (osprey.sites, osprey.chargers, osprey.hidden) == (2, 3, 1)
    assert osprey.speeds == {"standard": 1, "ultra_rapid": 1, "unknown": 1}
    assert osprey.statuses["planned"] == 1
    assert (day.total(), day.total(["rapid", "ultra_rapid"])) == (4, 2)
    assert day.networks["mer_uk"].sent_copy


def test_prices_leave_out_hidden_sites_and_sent_copies():
    places = [
        place(low=50.0, high=60.0),
        place(low=10.0, high=10.0, taxi=True),
        place("mer_uk", low=20.0, high=20.0),
    ]
    day = count(NOW, places, copies=["mer_uk"])
    assert day.prices == {"rapid": (1, 1, 50.0, 60.0)}
    assert day.networks["mer_uk"].prices == {"rapid": (1, 1, 20.0, 20.0)}


def test_a_day_is_the_date_in_the_uk():
    late = datetime(2026, 7, 1, 23, 30, tzinfo=UTC)
    assert count(late, []).date == date(2026, 7, 2)


def test_no_day_is_dropped_and_the_last_run_of_a_date_is_kept():
    days = [record(NOW + timedelta(days=n)) for n in range(400)]
    later = record(NOW + timedelta(hours=7), chargers=5, osprey="Osprey Charging")
    merged = merge(later, *days)
    assert len(merged.days) == 400
    assert merged.days[0].total() == 5
    assert merged.missing() == []
    assert merge(merged, merged) == merged
    assert merge(days[0], days[3]).missing() == [date(2026, 12, 29), date(2026, 12, 30)]
    # The newest name of a network is the one kept.
    assert merge(later, days[0]).names == {"osprey": "Osprey Charging"}


def test_the_file_reads_back_the_same_with_a_line_for_each_day(tmp_path):
    kept = merge(record(), record(NOW + timedelta(days=1)))
    file = tmp_path / "file.json"
    file.write_text(kept.text(), encoding="utf-8")
    assert load(file) == kept
    assert len([line for line in kept.text().splitlines() if '"date"' in line]) == 2


def test_the_committed_days_can_be_read_and_none_is_missing():
    kept = load(COMMITTED)
    assert kept.days[0].date == date(2026, 11, 29)
    assert kept.missing() == []
    assert COMMITTED.read_text(encoding="utf-8") == kept.text()
    # The figure of 28 December 2026 in findings/2026-12-29-01-two-counts-compared.md.
    assert next(d for d in kept.days if d.date == date(2026, 12, 28)).total() == 89_875


def test_the_map_files_are_counted(site):
    counted = count_map(site)
    (day,) = counted.days
    layer = json.loads((site / "data" / "locations.geojson").read_text(encoding="utf-8"))
    evses = sum(f["properties"]["evses"] for f in layer["features"])
    left_out = sum(
        network.statuses.get(status, 0)
        for network in day.networks.values()
        for status in our_statistics.NOT_COUNTED
    )
    assert day.total() + left_out == evses > 0
    for network in day.networks.values():
        assert sum(network.speeds.values()) == network.chargers
    assert set(counted.names) == set(day.networks)


def test_a_run_adds_the_day_to_those_kept_before(site, tmp_path, capsys):
    previous, out = tmp_path / "previous.json", tmp_path / "data" / "out.json"
    extra = record(datetime(2026, 10, 1, 4, 24, tzinfo=UTC))
    previous.write_text(extra.text(), encoding="utf-8")
    assert main(["--map", str(site), "--previous", str(previous), "--out", str(out)]) == 0
    kept = {day.date for day in load(COMMITTED).days} | {date(2026, 10, 1)}
    assert {day.date for day in load(out).days} == kept | {count_map(site).days[0].date}
    assert "days kept, 2026-10-01 to" in capsys.readouterr().out


def test_a_day_missed_lately_is_said_once_a_run(site, tmp_path, capsys, monkeypatch):
    today = count_map(site).days[0].made_at
    committed = tmp_path / "committed.json"
    days = [record(today - timedelta(days=n)) for n in (60, 3, 1)]
    committed.write_text(merge(*days).text(), encoding="utf-8")
    monkeypatch.setattr(our_statistics, "COMMITTED", committed)
    assert main(["--map", str(site), "--out", str(tmp_path / "out.json")]) == 0
    said = capsys.readouterr().out
    assert "::warning::" in said
    # The days since GitHub's 30 days are named, and older ones, which nothing can fill, are not.
    assert str(today.date() - timedelta(days=2)) in said
    assert str(today.date() - timedelta(days=40)) not in said


def test_a_first_run_has_no_file_from_before(site, tmp_path):
    out = tmp_path / "out.json"
    assert main(["--map", str(site), "--previous", str(tmp_path / "none"), "--out", str(out)]) == 0


def test_a_shorter_history_is_never_written_over_one_that_cannot_be_read(site, tmp_path, capsys):
    previous, out = tmp_path / "previous.json", tmp_path / "out.json"
    previous.write_text("{", encoding="utf-8")
    assert main(["--map", str(site), "--previous", str(previous), "--out", str(out)]) == 1
    assert not out.exists()
    assert "cannot be read" in capsys.readouterr().err


def test_map_files_that_are_not_there_are_an_error(tmp_path):
    with pytest.raises(StatisticsError, match="cannot be counted"):
        count_map(tmp_path)

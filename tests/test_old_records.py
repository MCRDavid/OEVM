"""An operator's own sites shown in place of another operator's older records of the same
places (own_sites_over_old_records, ADR 0037). No test touches the network."""

import dataclasses
import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from pipeline import publish, registry, run, status, transparency
from pipeline.registry import load_registry
from schema.operator import OperatorConfig

WHEN = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
# ChargePlace Scotland's record of Woodhill House, paired with EZO's in operators/ezo.yaml.
OLD = "chargeplace_scotland:GB:CPS:613166"
OWN = "ezo:GB:EGO:3284698"
# A made-up ChargePlace Scotland record that no pair names.
UNPAIRED = "chargeplace_scotland:GB:CPS:999999"


@pytest.fixture(scope="module")
def results():
    """The fixture run, with two made-up records added to ChargePlace Scotland's, each a copy
    of a real one: one with the id that EZO's decision pairs with its Woodhill House, and one
    with an id no pair names."""
    found = run.run_fixtures(load_registry())
    cps = next(r for r in found if r.operator_id == "chargeplace_scotland")
    template = cps.locations[0]
    cps.locations += [template.model_copy(update={"id": i}) for i in (OLD, UNPAIRED)]
    return found


def published(results, out, operators=None, **kwargs):
    kwargs.setdefault("mode", "fixtures")
    return publish.publish(results, operators or load_registry(), out, generated_at=WHEN, **kwargs)


def ids_on_map(out) -> set[str]:
    layer = json.loads((out / "data" / "locations.geojson").read_text())
    return {f["properties"]["id"] for f in layer["features"]}


def test_a_paired_older_record_is_left_off_while_the_own_location_is_on_the_map(results, tmp_path):
    out = published(results, tmp_path)
    on_map = ids_on_map(tmp_path)
    assert OWN in on_map and OLD not in on_map and UNPAIRED in on_map
    entry = out.manifest.operators["chargeplace_scotland"]
    assert entry.replaced == 1 and entry.replaced_ids == [OLD]
    assert entry.replaced_by == {"ezo": 1}
    assert entry.mapped == sum(i.startswith("chargeplace_scotland:") for i in on_map)
    key = publish.location_key(OLD)
    assert not (tmp_path / "data" / "loc" / key[:2] / f"{key}.json").exists()
    assert any("1 left off as copies of ezo's own feed" in line for line in out.report)
    assert out.manifest.operators["ezo"].replaced == 0


def test_the_older_record_stays_when_its_paired_own_location_is_not_on_the_map(results, tmp_path):
    without = [r for r in results if r.operator_id != "ezo"]
    out = published(without, tmp_path / "no-ezo")
    assert OLD in ids_on_map(tmp_path / "no-ezo")
    assert out.manifest.operators["chargeplace_scotland"].replaced == 0
    # EZO on the map, but not the location this record is paired with.
    trimmed = []
    for result in results:
        if result.operator_id == "ezo":
            kept = [loc for loc in result.locations if loc.id != OWN]
            result = dataclasses.replace(result, locations=kept)
        trimmed.append(result)
    published(trimmed, tmp_path / "no-pair")
    assert OLD in ids_on_map(tmp_path / "no-pair")


def test_the_older_record_stays_without_the_owners_decision(results, tmp_path):
    operators = load_registry()
    operators["ezo"] = operators["ezo"].model_copy(update={"own_sites_over_old_records": None})
    published(results, tmp_path, operators)
    assert OLD in ids_on_map(tmp_path)


def test_ezos_last_good_copy_also_leaves_the_older_record_off(results, tmp_path):
    before = tmp_path / "before"
    published(results, before, mode="live")
    ezo = next(r for r in results if r.operator_id == "ezo")
    kept, why = publish.last_good_copy(before, "ezo", load_registry()["ezo"], ezo.fetched_at)
    assert kept is not None, why
    without = [r for r in results if r.operator_id != "ezo"]
    out = published(without, tmp_path / "after", mode="live", kept=[kept])
    assert OLD not in ids_on_map(tmp_path / "after")
    assert out.manifest.operators["chargeplace_scotland"].replaced_by == {"ezo": 1}


def test_the_feed_health_page_lists_the_older_records_left_off(results, tmp_path):
    out = published(results, tmp_path)
    assert status.copy_rows(out.manifest, load_registry()) == [
        ("ChargePlace Scotland", "EZO", [OLD])
    ]


def test_only_ezo_records_the_decision_with_its_checked_pairs():
    operators = load_registry()
    decided = {
        i: c.own_sites_over_old_records
        for i, c in operators.items()
        if c.own_sites_over_old_records
    }
    assert list(decided) == ["ezo"]
    decision = decided["ezo"]
    assert (str(decision.decided), str(decision.checked)) == ("2026-12-01", "2026-12-02")
    assert decision.operator == "chargeplace_scotland"
    assert len(decision.locations) == 168
    assert len(set(decision.locations.values())) == 159
    assert decision.locations["613166"] == "3284698"


def test_the_transparency_page_shows_the_decision_in_ezos_row():
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    row = next(op for op in data["operators"] if op["id"] == "ezo")
    older = row["own_sites_over_old_records"]
    assert (older["operator"], older["locations"], older["decided"]) == (
        "chargeplace_scotland",
        168,
        "2026-12-01",
    )
    page = " ".join(transparency.outputs()[transparency.PAGE_PATH].split())
    assert "168 older records of its locations in ChargePlace Scotland&rsquo;s feed" in page


def _decision(**overrides) -> dict:
    data = {
        "decided": "2026-12-01",
        "basis": "The other feed still lists this network's sites after they moved.",
        "evidence_url": "https://example.invalid/move",
        "operator": "chargeplace_scotland",
        "checked": "2026-12-02",
        "locations": {"1": "2"},
    }
    data.update(overrides)
    return data


def test_the_decision_needs_a_known_party_ids_and_another_operator():
    config = load_registry()["ezo"].model_dump(mode="json")
    OperatorConfig.model_validate(config | {"own_sites_over_old_records": _decision()})
    for bad in (
        {"own_sites_over_old_records": _decision(operator="ezo")},
        {"own_sites_over_old_records": _decision(), "ocpi_party_id": "unknown"},
        {"own_sites_over_old_records": _decision(operator="Not An Id")},
        {"own_sites_over_old_records": _decision(locations={})},
        {"own_sites_over_old_records": _decision(locations={"1": ""})},
        {"own_sites_over_old_records": _decision(locations={" 1": "2"})},
        {"own_sites_over_old_records": _decision(locations={"1": "x" * 37})},
        {"own_sites_over_old_records": _decision(basis="They broke the law.")},
    ):
        with pytest.raises(ValidationError):
            OperatorConfig.model_validate(config | bad)


def test_the_registry_refuses_an_unknown_operator():
    operators = load_registry()
    operators["ezo"] = operators["ezo"].model_copy(
        update={
            "own_sites_over_old_records": operators["ezo"].own_sites_over_old_records.model_copy(
                update={"operator": "not_in_the_registry"}
            )
        }
    )
    problems = registry._copies_problems(operators)
    assert problems == [
        "ezo.yaml: own_sites_over_old_records names unknown operator 'not_in_the_registry'"
    ]

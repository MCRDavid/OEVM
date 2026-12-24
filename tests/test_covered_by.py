"""Switched-off networks whose sites reach the map through other operators' feeds
(covered_by, ADR 0039): shown on the feed health page with those feeds' colour. No test
touches the network."""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from pipeline import registry, run, status, transparency
from pipeline.registry import load_registry
from schema.operator import OperatorConfig, neutral_text
from schema.published import MapLayer
from tests.test_status import text_of

NOW = datetime(2026, 10, 8, 13, 0, tzinfo=UTC)

# The owner's request of 20 December 2026: these networks, through these feeds.
COVERED = {
    "drax_energy_solutions": (
        [
            "drax_group",
            "gfx_gb_drax",
            "drax_ista",
            "aldi",
            "travis_perkins",
            "volvo",
            "wccc_edgbaston",
            "southampton_apartment_hotels",
        ],
        ("GB", "GFX"),
    ),
    "easygo": (["ezo"], ("GB", "EGO")),
    "electric_blue": (["blink_charging_uk"], (None, None)),
    "elmtronics": (["mer_uk"], (None, None)),
    "evcp_solutions": (["monta"], ("GB", "CAG")),
    "hubsta": (["mer_uk"], (None, None)),
    "moto_charge": (["monta"], ("GB", "MOT")),
    "ubitricity": (["shell_recharge"], (None, None)),
}


@pytest.fixture(scope="module")
def logs(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("logs")
    assert run.main(["--fixtures", "--log-dir", str(folder)]) == 0
    return folder


@pytest.fixture(scope="module")
def published(tmp_path_factory) -> Path:
    """The fixture map files, with two made-up Moto CHARGE records added to Monta's, each a
    copy of a real Monta record under the codes GB MOT."""
    out = tmp_path_factory.mktemp("published")
    assert run.main(["--fixtures", "--publish", str(out)]) == 0
    path = out / "data" / "locations.geojson"
    layer = json.loads(path.read_text())
    template = next(f for f in layer["features"] if f["properties"]["op"] == "monta")
    for n in (1, 2):
        feature = copy.deepcopy(template)
        feature["properties"] |= {"id": f"monta:GB:MOT:moto-{n}", "key": f"{n:016x}"}
        layer["features"].append(feature)
    path.write_text(json.dumps(layer))
    return path


def test_only_the_recorded_networks_are_covered_and_all_are_switched_off():
    operators = load_registry()
    found = {
        i: (c.covered_by.operators, (c.covered_by.country_code, c.covered_by.party_id))
        for i, c in operators.items()
        if c.covered_by
    }
    assert found == COVERED
    for operator_id in COVERED:
        assert not operators[operator_id].enabled
        decided = "2026-12-24" if operator_id == "ubitricity" else "2026-12-20"
        assert str(operators[operator_id].covered_by.decided) == decided
    assert registry._covered_problems(operators) == []


def _decision(**overrides) -> dict:
    data = {
        "decided": "2026-12-20",
        "basis": "Its sites are in the other feed under its own party.",
        "evidence_url": "https://example.invalid/open-data",
        "operators": ["monta"],
    }
    data.update(overrides)
    return data


def test_the_decision_is_only_for_a_switched_off_operator_and_checked():
    config = load_registry()["moto_charge"].model_dump(mode="json")
    OperatorConfig.model_validate(config | {"covered_by": _decision()})
    OperatorConfig.model_validate(
        config | {"covered_by": _decision(country_code="GB", party_id="MOT")}
    )
    for bad in (
        {"covered_by": _decision(), "enabled": True},
        {"covered_by": _decision(operators=["moto_charge"])},
        {"covered_by": _decision(operators=[])},
        {"covered_by": _decision(operators=["monta", "monta"])},
        {"covered_by": _decision(operators=["Not An Id"])},
        {"covered_by": _decision(country_code="GB")},
        {"covered_by": _decision(party_id="MOT")},
        {"covered_by": _decision(country_code="GB", party_id="mo")},
        {"covered_by": _decision(basis="It is illegal not to publish.")},
    ):
        with pytest.raises(ValidationError):
            OperatorConfig.model_validate(config | bad)


def test_the_registry_rejects_unknown_or_switched_off_feeds():
    operators = load_registry()
    moto = operators["moto_charge"]
    for named, problem in (
        ("no_such_one", "moto_charge.yaml: covered_by names unknown operator 'no_such_one'"),
        ("gridserve", "moto_charge.yaml: covered_by names 'gridserve', which is switched off"),
    ):
        decision = moto.covered_by.model_copy(update={"operators": [named]})
        changed = operators | {"moto_charge": moto.model_copy(update={"covered_by": decision})}
        assert registry._covered_problems(changed) == [problem]


def test_locations_are_counted_under_its_codes_only_where_known(published):
    layer = MapLayer.model_validate_json(published.read_bytes())
    rows = {row.name: row for row in status.covered_rows(load_registry(), layer)}
    assert rows["Moto Charge"] == status.CoveredRow("Moto Charge", ["monta"], "GB MOT", 2)
    assert rows["EVCP Solutions"].count == 0
    assert rows["Electric Blue"] == status.CoveredRow(
        "Electric Blue", ["blink_charging_uk"], None, None
    )
    gfx = sum(1 for f in layer.features if f.properties.id.split(":")[1:3] == ["GB", "GFX"])
    assert gfx and rows["Drax Energy Solutions"].count == gfx
    # Without the map file nothing is counted.
    assert {row.count for row in status.covered_rows(load_registry(), None)} == {None}
    assert list(rows) == sorted(rows, key=str.casefold)


def test_the_colour_is_the_feeds_colour_or_red_when_nothing_is_on_the_map(logs):
    data = status.build(load_registry(), status.load_runs(logs), None, NOW)
    monta = status.colour(data.operators["monta"], NOW)
    assert monta == status.GREEN
    assert status.covered_colour(status.CoveredRow("x", ["monta"], "GB MOT", 2), data) == monta
    assert status.covered_colour(status.CoveredRow("x", ["monta"], None, None), data) == monta
    assert status.covered_colour(status.CoveredRow("x", ["monta"], "GB MOT", 0), data) == (
        status.RED
    )
    # The char.gy fixtures stop after two pages, so its feed shows some problems.
    assert status.colour(data.operators["chargy"], NOW) == status.YELLOW
    mixed = status.CoveredRow("x", ["monta", "chargy"], None, None)
    assert status.covered_colour(mixed, data) == status.YELLOW
    nothing = status.build(load_registry(), {}, None, NOW)
    assert status.covered_colour(status.CoveredRow("x", ["monta"], None, None), nothing) == (
        status.GREY
    )


def test_the_page_shows_them_through_their_feeds_and_not_as_switched_off(logs, published, tmp_path):
    page = status.outputs(logs, tmp_path / "out", None, NOW, published)[
        tmp_path / "out" / "status" / "index.html"
    ]
    text, _ = text_of(page)
    neutral_text(text)
    assert 'id="covered"' in page
    assert "8 of them are networks whose sites reach the map through other operators" in text
    assert "Moto Charge Monta GB MOT 2" in text
    assert "EVCP Solutions Monta GB CAG 0" in text
    assert "Elmtronics Mer UK Not known Not counted" in text
    assert 'aria-label="Working, through Monta"' in page
    assert 'aria-label="Not working: none of its locations are on the map"' in page
    assert "Moto Charge (through Monta)</li>" in page
    assert "Drax Energy Solutions (through 8 other feeds)</li>" in page
    assert "<strong>Through other feeds</strong>:" in page
    switched_off = page[page.index("<h2>Switched off</h2>") : page.index('id="covered"')]
    for operator_id in COVERED:
        name = load_registry()[operator_id].display_name
        assert f"</span> {name}</li>" not in switched_off
    # Every operator is still counted once.
    registry_size = len(load_registry())
    assert f"Of {registry_size} operators in the registry:" in text


def test_without_the_map_file_they_are_shown_but_not_counted(logs, tmp_path):
    page = status.outputs(logs, tmp_path / "out", None, NOW)[
        tmp_path / "out" / "status" / "index.html"
    ]
    text, _ = text_of(page)
    assert "Moto Charge Monta GB MOT Not counted: the map files were not available" in text
    assert "Moto Charge (through Monta)</li>" in page


def test_the_transparency_page_says_which_feed_carries_its_sites():
    page = transparency.render_html(transparency.build(load_registry()))
    assert (
        "No. Its sites reach the map through Monta&rsquo;s feed, so the feed health page shows "
        "it with that feed&rsquo;s colour, by the owner's decision of 2026-12-20" in page
    )
    assert "No. Its sites reach the map through the feeds of Drax Group, " in page

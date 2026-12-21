"""Believ: a copy read once from its public map (adapters/believ.py, ADR 0041). No network:
the map's answers come from tests/fixtures/believ/, served by a mock transport."""

import datetime as dt
import json
from pathlib import Path

import httpx
import pytest

from adapters import believ
from adapters.http import FeedError, PoliteClient
from adapters.ocpi_221.normalise import IssueLog
from pipeline import believ_map
from pipeline.registry import load_registry
from schema.operator import MapCopy, MissingPublishFlag, OperatorConfig

FIXTURES = Path(__file__).parent / "fixtures" / "believ"
# The map's public action ids, which the page sends to every visitor: not keys.
LOCATIONS_ACTION = "4069464a23bd983bb214b7d0b906bc0071bf42658e"  # pragma: allowlist secret
TARIFF_ACTION = "40b3a89c3f9fbb8576d596b0c0b7a3cd680c83326b"  # pragma: allowlist secret
NEW_ACTION = "ab" * 21
MADE_AT = dt.datetime(2026, 12, 21, 20, 0, tzinfo=dt.UTC)
# Sites are found by name: their ids are uuids, which the key scan would flag.
HAVELOCK = "Havelock Terrace"
LAWNSWOOD = "Lawnswood Crematorium Car Park"
PLUMBERS_ROW = "Plumbers Row"


class MapServer:
    """Answers as Believ's map does, from the fixtures, and records every request."""

    def __init__(self, *, locations_action: str = LOCATIONS_ACTION, success: bool = True):
        self.requests: list[httpx.Request] = []
        self.locations_action = locations_action
        self.success = success

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "GET" and path == "/map":
            return httpx.Response(200, text=(FIXTURES / "map.html").read_text())
        if path.endswith("/app/map/layout-4e53676e508afa2f.js"):
            text = (FIXTURES / "layout.js").read_text()
            return httpx.Response(200, text=text.replace(LOCATIONS_ACTION, self.locations_action))
        if path.endswith("/9984-cdbf17679fa42888.js"):
            return httpx.Response(200, text=(FIXTURES / "chunk-9984.js").read_text())
        if path.endswith("/charging-stations"):
            site = path.split("/")[3]
            return httpx.Response(200, text=(FIXTURES / "stations" / f"{site}.json").read_text())
        if request.method == "POST" and path == "/map":
            action = request.headers["Next-Action"]
            argument = json.loads(request.content)[0]
            if action == self.locations_action:
                text = (FIXTURES / "sites.txt").read_text()
                if not self.success:
                    text = text.replace('"success":true', '"success":false')
                return httpx.Response(200, text=text)
            if action == TARIFF_ACTION:
                answer = FIXTURES / "tariffs" / f"{argument['connectorId']}.txt"
                if answer.exists():
                    return httpx.Response(200, text=answer.read_text())
                return httpx.Response(200, text='0:{"a":"$@1"}\n1:{"result":null,"success":true}\n')
        return httpx.Response(404, text="not found")


def config(**update) -> OperatorConfig:
    decisions = {
        "adapter": "custom",
        "map_copy": MapCopy(
            decided=dt.date(2026, 12, 21),
            basis="The owner decided on 21 December 2026 to read Believ's map once (ADR 0041).",
            map_url=believ.MAP_URL,
            folder="read_copies/believ",
            made_at=MADE_AT,
            seconds_between_requests=2,
        ),
        "missing_publish_flag": MissingPublishFlag(
            decided=dt.date(2026, 12, 21),
            basis="Test decision: Believ's map gives no publish flag.",
            evidence_url=believ.MAP_URL,
        ),
    }
    return load_registry()["believ"].model_copy(update={**decisions, **update})


def read(server: MapServer | None = None):
    server = server or MapServer()
    with PoliteClient(
        believ_map.map_client_config(config()),
        transport=httpx.MockTransport(server),
        sleep=lambda _s: None,
    ) as client:
        copy, log = believ.read_map(client, now=lambda: MADE_AT)
    return copy, log, server


@pytest.fixture
def copied(tmp_path, monkeypatch):
    """A copy read from the fixtures and written where fetch() looks for it."""
    copy, _, _ = read()
    believ.write_copy(copy, tmp_path / "read_copies" / "believ")
    monkeypatch.setattr(believ, "ROOT", tmp_path)
    return tmp_path


def fetched(cfg: OperatorConfig | None = None):
    return believ.fetch(cfg or config(), client=None)


def location(result, name: str):
    return next(loc for loc in result.locations if loc.name == name)


# Reading the map


def test_the_actions_are_found_by_name_in_the_pages_own_scripts():
    _, _, server = read()
    first = [str(r.url) for r in server.requests[:3]]
    assert first[0] == believ.MAP_URL
    # The map's own script is read first; the other script is read only because the
    # tariff action is not in the first.
    assert first[1].endswith("/app/map/layout-4e53676e508afa2f.js")
    assert first[2].endswith("/9984-cdbf17679fa42888.js")


def test_a_rebuilt_page_with_new_action_ids_is_still_read():
    copy, _, server = read(MapServer(locations_action=NEW_ACTION))
    assert copy["sites"]["count"] == 3
    posts = [r for r in server.requests if r.method == "POST"]
    assert posts[0].headers["Next-Action"] == NEW_ACTION


def test_a_page_whose_scripts_name_no_action_stops_the_read():
    class NoActions(MapServer):
        def __call__(self, request):
            if request.url.path.endswith(".js"):
                self.requests.append(request)
                return httpx.Response(200, text="nothing here")
            return super().__call__(request)

    with pytest.raises(FeedError, match="getConnectorTariff, getLocations"):
        read(NoActions())


def test_the_site_list_asks_for_the_whole_uk_500_at_a_time():
    _, _, server = read()
    post = next(r for r in server.requests if r.headers.get("Next-Action") == LOCATIONS_ACTION)
    assert json.loads(post.content) == [
        {
            "charging_speed_ids": [],
            "origin_lat": 54.0,
            "origin_lng": -2.5,
            "radius": 1_000_000,
            "limit": 500,
            "offset": 0,
        }
    ]
    assert post.headers["content-type"] == "application/json"


def test_a_list_that_does_not_succeed_stops_the_read():
    with pytest.raises(FeedError, match="did not succeed"):
        read(MapServer(success=False))


def test_each_site_s_chargers_and_each_connector_s_tariff_are_read_once():
    copy, _, server = read()
    stations = [r for r in server.requests if r.url.path.endswith("/charging-stations")]
    tariffs = [r for r in server.requests if r.headers.get("Next-Action") == TARIFF_ACTION]
    assert len(stations) == 3
    assert len(tariffs) == 10 == len(copy["tariffs"]["by_connector"])
    # 2 + 3 scripts and page, 1 list, 3 sites, 10 connectors.
    assert len(server.requests) == 17


def test_every_request_goes_to_the_map_s_host_with_no_key():
    _, _, server = read()
    assert {r.url.host for r in server.requests} == {believ.MAP_HOST}
    assert all("authorization" not in r.headers for r in server.requests)
    assert all("OEVM" in r.headers["user-agent"] for r in server.requests)


def test_the_map_host_gets_at_least_2_seconds_and_not_the_api_s_limits():
    cfg = believ_map.map_client_config(config())
    assert cfg.rate_limit.min_seconds_between_requests == 2
    assert cfg.rate_limit.limits == []
    assert cfg.auth.method == "none"
    slower = config(map_copy=config().map_copy.model_copy(update={"seconds_between_requests": 5}))
    assert believ_map.map_client_config(slower).rate_limit.min_seconds_between_requests == 5


def test_the_copy_keeps_the_answers_as_read_with_the_time_the_read_finished(tmp_path):
    copy, _, _ = read()
    hashes = believ.write_copy(copy, tmp_path)
    assert sorted(hashes) == ["sites.json.gz", "stations.json.gz", "tariffs.json.gz"]
    again = believ.read_copy(tmp_path)
    assert again == json.loads(json.dumps(copy))
    assert {again[name]["made_at"] for name in believ.COPY_FILES} == {"2026-12-21T20:00:00Z"}
    sites = json.loads((FIXTURES / "sites.txt").read_text().splitlines()[1][2:])
    assert again["sites"]["items"] == sites["result"]["items"]


def test_a_copy_whose_files_come_from_different_reads_is_refused(tmp_path):
    copy, _, _ = read()
    copy["tariffs"]["made_at"] = "2026-12-22T09:00:00Z"
    believ.write_copy(copy, tmp_path)
    with pytest.raises(FeedError, match="same read"):
        believ.read_copy(tmp_path)


def test_the_one_off_read_writes_the_copy_and_a_readme_with_its_hashes(tmp_path, monkeypatch):
    server = MapServer()

    def client(cfg, notice):
        return PoliteClient(
            cfg, transport=httpx.MockTransport(server), sleep=lambda _s: None, notice=notice
        )

    monkeypatch.setattr(believ_map, "PoliteClient", client)
    assert believ_map.main(["--out", str(tmp_path)]) == 0
    hashes = (tmp_path / "README.md").read_text()
    for name in ("sites.json.gz", "stations.json.gz", "tariffs.json.gz"):
        assert (tmp_path / name).exists()
        assert name in hashes
    assert "Sites: 3." in hashes
    assert f"{len(server.requests)} requests to {believ.MAP_HOST}." in hashes


def test_a_failed_read_writes_nothing(tmp_path, monkeypatch):
    def client(cfg, notice):
        return PoliteClient(
            cfg,
            transport=httpx.MockTransport(MapServer(success=False)),
            sleep=lambda _s: None,
            notice=notice,
        )

    monkeypatch.setattr(believ_map, "PoliteClient", client)
    assert believ_map.main(["--out", str(tmp_path / "copy")]) == 1
    assert not (tmp_path / "copy").exists()


def test_a_post_is_refused_from_a_client_that_holds_a_key():
    with (
        PoliteClient(
            config(), transport=httpx.MockTransport(MapServer()), key="not-a-real-key"
        ) as client,
        pytest.raises(FeedError, match="holds a key"),
    ):
        client.post_json(believ.MAP_URL, [{}])


# Reshaping the copy


@pytest.mark.parametrize(
    ("formatted", "expected"),
    [
        (
            "Havelock Terrace, Greater London SW8 4AT, GBR",
            ("Havelock Terrace", "Greater London", "SW8 4AT", "GBR"),
        ),
        ("Stepney Way, London E11DB, GBR", ("Stepney Way", "London", "E11DB", "GBR")),
        ("Otley Road, Leeds LS16 8AA, GBR", ("Otley Road", "Leeds", "LS16 8AA", "GBR")),
        ("Car Park, High Street, Leeds, GBR", ("Car Park, High Street", "Leeds", None, "GBR")),
        ("", (None, None, None, None)),
    ],
)
def test_the_one_line_address_is_split_at_the_postcode(formatted, expected):
    parts = believ.split_address(formatted)
    assert (parts["address"], parts["city"], parts["postal_code"], parts["country"]) == expected


def test_each_site_becomes_a_location_dated_as_read(copied):
    result = fetched()
    assert sorted(loc.name for loc in result.locations) == [HAVELOCK, LAWNSWOOD, PLUMBERS_ROW]
    assert result.fetched_at == MADE_AT
    havelock = location(result, HAVELOCK)
    assert havelock.address.postal_code == "SW8 4AT"
    assert havelock.provenance.method == "operator_website"
    assert havelock.provenance.fetched_at == MADE_AT
    assert any("no request was made" in line for line in result.issues)


def test_each_charger_is_an_evse_with_its_label_and_no_status(copied):
    result = fetched()
    havelock = location(result, HAVELOCK)
    assert sorted(e.physical_reference for e in havelock.evses) == ["A0175", "A0176"]
    assert {e.status for loc in result.locations for e in loc.evses} == {"unknown"}


def test_plug_types_and_power_are_read_as_published(copied):
    result = fetched()
    ccs = location(result, PLUMBERS_ROW).evses[0].connectors
    assert {(c.standard, c.format, c.power_type, c.max_kw) for c in ccs} == {
        ("IEC_62196_T2_COMBO", "cable", "dc", 240)
    }
    type2 = location(result, LAWNSWOOD).evses[0].connectors
    # Type 2 gives no number of phases and no format, so both stay unknown.
    assert {(c.standard, c.format, c.power_type, c.max_kw) for c in type2} == {
        ("IEC_62196_T2", "unknown", "unknown", 10.35)
    }


def test_tariff_segments_become_timed_energy_prices(copied):
    result = fetched()
    tariffs = {t.id.split(":")[-1]: t for t in result.tariffs}
    fast = next(t for t in result.tariffs if len(t.elements) == 2)
    windows = [(e.restrictions.start_time, e.restrictions.end_time) for e in fast.elements]
    assert windows == [("00:00", "06:00"), ("06:00", "00:00")]
    assert [str(e.price_components[0].price) for e in fast.elements] == ["0.54996", "0.66"]
    assert len(tariffs) == 2


def test_the_overstay_fee_is_said_in_words_without_its_figure():
    issues = IssueLog()
    raw = json.loads(
        (FIXTURES / "tariffs").glob("7fa4*.txt").__next__().read_text().split("\n")[1][2:]
    )
    record = believ.ocpi_tariff(raw["result"], "2026-12-21T20:00:00Z", issues)
    text = record["tariff_alt_text"][0]["text"]
    assert text == (
        "An overstay fee, not in the price shown, applies from 60 minutes after charging ends "
        "between 09:30 and 18:30."
    )
    assert "0.05" not in text and "5p" not in text
    allday = json.loads(
        (FIXTURES / "tariffs").glob("627b*.txt").__next__().read_text().split("\n")[1][2:]
    )
    record = believ.ocpi_tariff(allday["result"], "2026-12-21T20:00:00Z", issues)
    assert record["tariff_alt_text"][0]["text"].endswith("after charging ends.")
    assert "restrictions" not in record["elements"][0]


def test_a_session_fee_is_not_read_and_the_log_says_so():
    issues = IssueLog()
    raw = {
        "id": "t1",
        "currency": "GBP",
        "tariff_version_details": {"session_fee": 1.0},
        "tariff_segment_details": [{"start_time": "00:00", "end_time": "24:00", "kwh_price": 0.5}],
    }
    record = believ.ocpi_tariff(raw, "2026-12-21T20:00:00Z", issues)
    assert len(record["elements"]) == 1
    assert issues.lines() == ["tariff 't1' session_fee not read"]


def test_connectors_with_no_tariff_have_no_price(copied):
    result = fetched()
    connectors = [c for loc in result.locations for e in loc.evses for c in e.connectors]
    priced = [c for c in connectors if c.tariff_ids]
    assert len(connectors) == 10 and len(priced) == 3


def test_without_the_publish_flag_decision_no_site_is_kept(copied):
    result = fetched(config(missing_publish_flag=None))
    assert result.locations == []


def test_no_copy_decision_means_nothing_is_read():
    with pytest.raises(FeedError, match="no map copy"):
        believ.fetch(config(map_copy=None), client=None)


# The decision in the operator file


def test_a_map_copy_needs_the_custom_adapter_and_its_own_folder():
    data = config().model_dump(mode="json")
    data["map_copy"]["folder"] = "read_copies/other"
    data["adapter"] = "ocpi_221"
    with pytest.raises(ValueError) as error:
        OperatorConfig.model_validate(data)
    assert "custom adapter" in str(error.value)
    assert "read_copies/believ" in str(error.value)


def test_the_map_s_gap_is_never_below_2_seconds():
    data = config().model_dump(mode="json")
    data["map_copy"]["seconds_between_requests"] = 1
    with pytest.raises(ValueError, match="greater than or equal to 2"):
        OperatorConfig.model_validate(data)

"""Tests for the transparency page (pipeline/transparency.py)."""

import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from pipeline import transparency
from pipeline.project import REPOSITORY_URL, SITE_URL
from pipeline.registry import load_registry
from schema.operator import OperatorConfig, neutral_text

FIXTURES = Path(__file__).parent / "fixtures"


class TextAndTags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.text: list[str] = []
        self.tags: list[tuple[str, dict]] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


def parse(page: str) -> TextAndTags:
    parser = TextAndTags()
    parser.feed(page)
    return parser


@pytest.fixture(scope="module")
def page() -> str:
    return transparency.outputs()[transparency.PAGE_PATH]


def test_committed_page_and_json_are_up_to_date():
    for path, text in transparency.outputs().items():
        assert path.read_text(encoding="utf-8") == text, (
            f"{path.name} is out of date: run 'uv run python -m pipeline.transparency'"
        )
    assert transparency.main(["--check"]) == 0


def test_page_lists_every_operator_and_finding(page):
    text = " ".join(parse(page).text)
    for config in load_registry().values():
        assert config.display_name in text
        for finding in config.findings:
            assert " ".join(finding.summary.split()) in " ".join(text.split())


def test_page_shows_the_short_disclaimer_and_required_links(page):
    assert transparency.short_disclaimer() in " ".join(parse(page).text)
    footer = page[page.index("<footer>") :]
    # DISCLAIMER.md asks for the short version in the footer of every page.
    assert html.escape(transparency.short_disclaimer(), quote=True) in footer
    hrefs = {attrs.get("href") for tag, attrs in parse(page).tags if tag == "a"}
    # The documents are published on the site (pipeline/documents.py).
    for path in ("disclaimer", "data-licences", "privacy", "security", "report"):
        assert f"../{path}/" in hrefs


def test_page_loads_nothing_from_anywhere_else(page):
    tags = parse(page).tags
    assert not [t for t, _ in tags if t in ("script", "img", "iframe")]
    # The only link tag is the page's canonical address, which loads nothing.
    assert [a for t, a in tags if t == "link"] == [
        {"rel": "canonical", "href": f"{SITE_URL}transparency/"}
    ]
    assert not [a for _, a in tags if "src" in a]
    assert "@import" not in page and "url(" not in page


def test_page_is_british_english_and_neutral(page):
    assert '<html lang="en-GB">' in page
    assert chr(0x2014) not in page  # no em dashes
    neutral_text(" ".join(parse(page).text))


def test_rate_limits_show_our_setting_and_the_regulation(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    assert "set no limit" in data["regulation"]["summary"]
    for op in data["operators"]:
        rate = op["rate_limit"]
        gap, per_hour = rate["our_gap_seconds"], rate["our_max_per_hour"]
        assert gap >= 1
        # per_hour requests a gap apart fit in an hour; one more would not.
        assert (per_hour - 1) * gap < 3600 <= per_hour * gap


def test_a_decision_on_missing_publish_flags_is_shown(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    decisions = {op["id"]: op["missing_publish_flag"] for op in data["operators"]}
    assert decisions["jolt"]["decided"] == "2026-10-08"
    assert decisions["chargy"] is None
    assert "Locations with no publish flag" in page
    assert "Shown: Jolt publishes this feed itself" in " ".join(page.split())


def test_each_published_limit_names_its_publisher(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    published = [p for op in data["operators"] for p in op["rate_limit"]["published"]]
    assert published and all(p["publisher"] for p in published)
    assert "Published limit (operator or its data host)" in page
    assert "published by Eco-Movement" in page and "published by Gridserve" in page


@pytest.mark.parametrize(("gap", "expected"), [(2, 1800), (7, 515), (30, 120), (125, 29)])
def test_hourly_maximum(gap, expected):
    assert transparency.max_per_hour(gap) == expected


def test_text_from_the_registry_is_escaped():
    config = OperatorConfig.model_validate(
        {
            "id": "example_operator",
            "display_name": "Example <b>Operator</b>",
            "ocpi_country_code": "unknown",
            "ocpi_party_id": "unknown",
            "adapter": "unknown",
            "base_url": "unknown",
            "auth": {"method": "unknown"},
            "supports_single_location": "unknown",
            "cors": "unknown",
            "engagement": {"status": "unknown"},
            "findings": [
                {"date": "2026-10-07", "kind": "data_quality", "summary": "<script>x</script>"}
            ],
            "enabled": False,
        }
    )
    page = transparency.render_html(transparency.build({config.id: config}))
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "<b>Operator</b>" not in page


def test_runs_are_on_the_feed_health_page_not_here(page):
    assert 'href="../status/"' in page
    assert "latest_run" not in transparency.outputs()[transparency.JSON_PATH]


def test_url_templates_are_not_links(page):
    hrefs = [attrs.get("href", "") for tag, attrs in parse(page).tags if tag == "a"]
    assert not [href for href in hrefs if "{" in href]
    assert "<code>https://api.joltcharge.com/v1/uk/public/tariffs/{tariffId}</code>" in page


def test_last_reviewed_counts_resolved_dates():
    config = OperatorConfig.model_validate(
        {
            "id": "example_operator",
            "display_name": "Example Operator",
            "ocpi_country_code": "unknown",
            "ocpi_party_id": "unknown",
            "adapter": "unknown",
            "base_url": "unknown",
            "auth": {"method": "unknown"},
            "supports_single_location": "unknown",
            "cors": "unknown",
            "engagement": {"status": "unknown"},
            "findings": [
                {
                    "date": "2026-10-07",
                    "kind": "data_quality",
                    "summary": "Prices were missing.",
                    "status": "resolved",
                    "resolved_date": "2026-11-20",
                }
            ],
            "enabled": False,
        }
    )
    assert transparency.last_reviewed({config.id: config}) == "2026-11-20"


# The engagement log

REQUEST = {
    "date": "2026-10-01",
    "action": "request_sent",
    "channel": "web_form",
    "summary": "Requested access through the operator's form.",
}


def operator_with(engagement: dict, **overrides) -> OperatorConfig:
    data = {
        "id": "example_operator",
        "display_name": "Example Operator",
        "ocpi_country_code": "unknown",
        "ocpi_party_id": "unknown",
        "adapter": "unknown",
        "base_url": "unknown",
        "auth": {"method": "unknown"},
        "supports_single_location": "unknown",
        "cors": "unknown",
        "engagement": engagement,
        "enabled": False,
    }
    data.update(overrides)
    return OperatorConfig.model_validate(data)


def test_every_operator_appears_in_the_engagement_table(page):
    table = page[page.index("Access status for every known operator") :]
    table = table[: table.index("</table>")]
    for config in load_registry().values():
        assert html.escape(config.display_name) in table


def test_status_is_dated_by_the_latest_log_entry():
    check = {
        "date": "2026-10-09",
        "action": "page_checked",
        "summary": "Read the page.",
        "evidence_url": "https://example.invalid/open-data",
    }
    config = operator_with(
        {
            "status": "key_on_request",
            "evidence": [{"date": "2026-10-02", "url": "https://example.invalid/open-data"}],
            "log": [check],
        }
    )
    assert transparency.engagement_headline(config.engagement) == (
        "Key issued on request (as of 2026-10-09)"
    )
    assert transparency.last_reviewed({config.id: config}) == "2026-10-09"


def test_requests_and_responses_are_shown_as_dates_not_day_counts():
    chase = {**REQUEST, "date": "2026-10-15", "action": "follow_up_sent"}
    check = {"date": "2026-10-29", "action": "page_checked", "summary": "Checked for a reply."}
    config = operator_with(
        {"status": "requested_no_reply", "log": [REQUEST, chase, check]},
        access_requested="2026-10-01",
    )
    assert transparency.engagement_headline(config.engagement) == (
        "Requested, no reply (as of 2026-10-29)"
    )
    view = transparency.operator_view(config)
    assert view["access_requested"] == "2026-10-01"
    assert view["engagement"]["last_request"] == "2026-10-15"
    assert view["engagement"]["last_response"] is None
    assert view["engagement"]["last_response_text"] == "None recorded"
    page = transparency.render_html(transparency.build({config.id: config}))
    section = page[
        page.index("<h2>Access and engagement</h2>") : page.index("<h2>Rate limits</h2>")
    ]
    assert not re.search(r"\bdays?\b", " ".join(parse(section).text))


def test_the_last_response_is_shown_with_its_date():
    reply = {
        "date": "2026-10-05",
        "action": "reply_received",
        "channel": "email",
        "summary": "The operator replied that the request is being reviewed.",
        "evidence_url": "https://example.invalid/reply",
    }
    config = operator_with(
        {"status": "requested_awaiting_decision", "log": [REQUEST, reply]},
        access_requested="2026-10-01",
    )
    view = transparency.operator_view(config)
    assert view["engagement"]["last_response"] == {
        "date": "2026-10-05",
        "action": "reply_received",
    }
    assert view["engagement"]["last_response_text"] == "2026-10-05 (Reply received)"


def test_an_operator_never_asked_shows_no_request_sent():
    config = operator_with({"status": "unknown"})
    assert transparency.last_response_text(config.engagement) == "No request sent"


def test_an_undated_status_says_so():
    config = operator_with({"status": "unknown"})
    assert transparency.engagement_headline(config.engagement) == (
        "Not yet established (no dated check yet)"
    )


def test_a_declined_request_shows_the_operators_words_and_saved_copy():
    decline = {
        "date": "2026-10-20",
        "action": "request_declined",
        "channel": "email",
        "summary": "The operator replied that it does not offer a feed to individuals.",
        "quote": "We are <not> able to offer access.",
        "evidence_file": "evidence/example_operator/2026-10-20-reply.md",
    }
    config = operator_with(
        {"status": "request_declined", "log": [REQUEST, decline]},
        access_requested="2026-10-01",
    )
    page = transparency.render_html(transparency.build({config.id: config}))
    assert "&ldquo;We are &lt;not&gt; able to offer access.&rdquo;" in page
    assert f"{REPOSITORY_URL}/blob/main/evidence/example_operator/2026-10-20-reply.md" in page
    neutral_text(" ".join(parse(page).text))


def test_a_decision_to_swap_back_coordinates_is_shown(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    decisions = {op["id"]: op["swapped_coordinates"] for op in data["operators"]}
    decided = {
        "bright_green": "2026-10-23",
        "clenergy_ev": "2026-10-09",
        "evolt": "2026-10-10",
        "geniepoint": "2026-10-09",
    }
    assert all(decisions[k]["decided"] == date for k, date in decided.items())
    assert all(v is None for k, v in decisions.items() if k not in decided)
    text = " ".join(page.split())
    assert "obviously missing a minus sign, are corrected and marked" in text
    named = [k for k, v in decisions.items() if v and v["sign_missing"]]
    assert named == ["bright_green"]
    assert "although the point as published is inside the UK: Kiln Farm Station (MK11 3LW" in text


def test_a_decision_on_zero_price_tariffs_is_shown(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    decisions = {op["id"]: op["zero_price_tariffs"] for op in data["operators"]}
    assert {k: (v["decided"], v["tariffs"]) for k, v in decisions.items() if v} == {
        "amey_ev_charging": ("2026-12-20", 1),
        "scottishpower_recharge": ("2026-10-11", 1),
        "urban_fox": ("2026-10-23", 8),
    }
    text = " ".join(page.split())
    assert "1 tariff whose prices are all zero, named by exact id, shows" in text
    assert "by the owner's decision of 2026-10-11" in text


def test_a_decision_to_read_one_voltage_as_another_is_shown(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    decisions = {op["id"]: op["line_to_line_voltage"] for op in data["operators"]}
    assert {k: (v["published_volts"], v["read_as_volts"]) for k, v in decisions.items() if v} == {
        "blink_charging_uk": (400, 230),
        "bp_pulse": (400, 230),
    }
    text = " ".join(page.split())
    assert "AC connectors that give 400 V and no power figure have their power worked out" in text
    assert "at 230 V, each saying so, by the owner's decision of 2026-10-30" in text


def test_a_decision_to_add_vat_is_shown_with_what_was_seen_across_operators(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    decisions = {op["id"]: op["vat_not_stated"] for op in data["operators"]}
    assert {k: (v["decided"], v["add_percent"]) for k, v in decisions.items() if v} == {
        "chargy": ("2026-10-22", 20),
        "clenergy_ev": ("2026-10-22", 20),
        "globe_ev": ("2026-10-23", 20),
        "roam": ("2026-10-26", 20),
        "aldi": ("2026-10-29", 20),
        "allego": ("2026-10-29", 20),
        "blink_charging_uk": ("2026-10-29", 20),
        "bp_pulse": ("2026-10-30", 20),
        "drax_group": ("2026-10-29", 20),
        "drax_ista": ("2026-10-29", 20),
        "ev_point": ("2026-10-29", 20),
        "gfx_gb_drax": ("2026-10-29", 20),
        "lidl": ("2026-10-29", 20),
        "raw_charging": ("2026-10-29", 20),
        "shell_recharge": ("2026-10-29", 20),
        "southampton_apartment_hotels": ("2026-10-29", 20),
        "travis_perkins": ("2026-10-29", 20),
        "volvo": ("2026-10-29", 20),
        "wccc_edgbaston": ("2026-10-29", 20),
        "tesla": ("2026-12-01", 20),
        "ezo": ("2026-12-01", 20),
    }
    text = " ".join(page.split())
    assert "Prices that give no VAT rate have VAT at 20% added, by the owner's decision" in text
    assert '<h2 id="vat">VAT in prices</h2>' in page
    assert "10 of the 12 operators fetched gave a VAT rate" in text
    assert "<li>char.gy: 20%, decided 2026-10-22" in text
    assert "<li>Clenergy EV: 20%, decided 2026-10-22" in text
    assert "<li>Globe EV: 20%, decided 2026-10-23" in text
    assert "<li>Roam: 20%, decided 2026-10-26" in text
    assert "<li>Allego: 20%, decided 2026-10-29" in text
    assert "<li>RAW Charging: 20%, decided 2026-10-29" in text


def test_a_decision_not_to_read_floor_levels_is_shown(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    decisions = {op["id"]: op["floor_level_not_read"] for op in data["operators"]}
    assert {k: v["decided"] for k, v in decisions.items() if v} == {
        "allego": "2026-10-30",
        "mfg_ev_power": "2026-10-30",
    }
    text = " ".join(page.split())
    assert (
        "No floor level is shown for its charge points, by the owner's decision of 2026-10-30"
    ) in text


def test_decisions_to_read_connector_fields_are_shown(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    sockets = {op["id"]: op["socket_types"] for op in data["operators"] if op["socket_types"]}
    statuses = [op["id"] for op in data["operators"] if op["status_from_connectors"]]
    assert list(sockets) == statuses == ["bright_green"]
    assert sockets["bright_green"]["types"] == {
        "Type 2": "IEC_62196_T2",
        "CCS 2": "IEC_62196_T2_COMBO",
    }
    text = " ".join(page.split())
    assert "its socket_type is read: &ldquo;Type 2&rdquo; as IEC_62196_T2" in text
    assert "it is taken from its connectors' status when they all give the same" in text


def test_a_decision_to_read_stated_vat_as_in_the_price_is_shown(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    decisions = {op["id"]: op["vat_in_price"] for op in data["operators"]}
    assert {k: v["decided"] for k, v in decisions.items() if v} == {
        "bright_green": "2026-10-23",
        "esb_ecars": "2026-10-29",
        "esb_energy": "2026-10-29",
    }
    text = " ".join(page.split())
    assert "The VAT each price states is read as already in the price, so it is not" in text
    assert "<li>BrightGreen: decided 2026-10-23" in text
    assert "<li>ESB ecars (Northern Ireland): decided 2026-10-29" in text
    assert "<li>Pod: decided" not in text


def test_a_decision_to_use_a_related_operators_tariffs_is_shown(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    decisions = {op["id"]: op["tariffs_from"] for op in data["operators"]}
    related = {"chargeplace_scotland": ["evolt"], "evolt": ["chargeplace_scotland"]}
    related["pogo_charge"] = ["evolt"]
    assert {k: v["operators"] for k, v in decisions.items() if v} == related
    assert all(decisions[k]["decided"] == "2026-10-10" for k in related)
    text = " ".join(page.split())
    assert "name a tariff only Evolt Network publishes are priced from that exact tariff" in text
    assert "never by name, by the owner's decision of 2026-10-10" in text
    assert ".. " not in " ".join(" ".join(parse(page).text).split())


def test_limits_read_per_key_are_shown_with_the_owners_decision(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    per_key = {op["id"]: op["rate_limit"]["per_key"] for op in data["operators"]}
    decided = {i for i, v in per_key.items() if v}
    assert "ubitricity" in decided and "chargy" not in decided
    assert {per_key[i]["decided"] for i in decided} == {"2026-10-29"}
    text = " ".join(page.split())
    assert "Limits read per key by the owner's decision of 2026-10-29" in text


def test_limits_read_as_an_allowance_are_shown_with_the_owners_decision(page):
    data = json.loads(transparency.outputs()[transparency.JSON_PATH])
    allowance = {op["id"]: op["rate_limit"]["allowance"] for op in data["operators"]}
    decided = {i for i, v in allowance.items() if v}
    assert "ubitricity" in decided and "chargy" not in decided
    assert {(allowance[i]["decided"], allowance[i]["at_once"]) for i in decided} == {
        ("2026-10-29", 5)
    }
    text = " ".join(page.split())
    assert (
        "Limits read as an allowance, at most 5 requests at once, by the owner's decision of "
        "2026-10-29" in text
    )
    assert "At most 5 requests go to the host at the same time, started at least 1 s apart" in text
    assert "brings back 125 s between requests with each key" in text

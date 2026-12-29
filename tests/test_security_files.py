"""Checks for the security policy, security.txt and issue forms.

The security.txt check depends on today's date on purpose: it fails when fewer than 30
days remain before Expires, as a reminder to renew the file.
"""

import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from pipeline.project import REPOSITORY_URL

ROOT = Path(__file__).resolve().parent.parent
SECURITY_TXT = ROOT / "site" / ".well-known" / "security.txt"
REPORT_URL = f"{REPOSITORY_URL}/security/advisories/new"
POLICY_URL = f"{REPOSITORY_URL}/blob/main/SECURITY.md"
# Keys such as Jolt's shared apiKey look like this. None may be committed.
KEY_LIKE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
# Recorded feed data holds operators' own record ids, and the lock file holds hashes.
KEY_SCAN_SKIPPED = ("tests/fixtures/", "uv.lock")
# Public notice ids on the government's Contracts Finder site, cited in the blueprint, and
# feed addresses an operator links on its own public page with no key: the id in them names
# the operator's account on its data host (operators/arnold_clark_charge.yaml and
# operators/scottishpower_recharge.yaml).
PUBLISHED_FEED_ADDRESSES = {
    "https://api.fuuse.io/opendata/e6397b95-1624-49cd-824d-ab2f9dfe7294/",
    "https://api.fuuse.io/opendata/e11a667d-c56a-468f-b8d3-a50b41628292/",
    # 3ti's six sites, as its own public charge points page reads them (operators/three_ti.yaml).
    "https://api.fuuse.io/opendata/c3947832-9352-41fa-96c1-831215eea8e0/",
    "https://api.fuuse.io/opendata/4a5b700e-6a15-40f3-92cc-dcc8732a92e0/",
    "https://api.fuuse.io/opendata/6cd94287-a370-48ae-8079-a514a8ac2c7b/",
    "https://api.fuuse.io/opendata/36bd06f3-5184-4939-a7a1-4c0c1dec5583/",
    "https://api.fuuse.io/opendata/542c7548-899e-43e8-854c-05fd0f76dc70/",
    "https://api.fuuse.io/opendata/6922c10c-4f17-4929-bf7a-32c4a6075277/",
    # Enfield Council's Fuuse feed, as its electric vehicle charging page links it.
    "https://api.fuuse.io/opendata/d73a73f9-d063-456c-9f25-b51765e5747f/",
    # Amey EV Charging's three areas, as its open data access page links them
    # (operators/amey_ev_charging.yaml).
    "https://api.fuuse.io/opendata/75fadbe8-1873-473c-a901-5c2e8ccb0562/",
    "https://api.fuuse.io/opendata/7955a9cd-44c2-4b98-a79e-416a2afeda7b/",
    "https://api.fuuse.io/opendata/933989b8-cae6-4d7e-a423-8b6584ffbc2d/",
}
# Record ids an operator publishes in its open data, named in an owner's decision in its
# operator file (zero_price_tariffs in operators/scottishpower_recharge.yaml, ADR 0022).
PUBLISHED_RECORD_IDS = {
    "2bf0030b-e446-473f-96ef-76de022b87e9",
}
# Amey EV Charging's training tariff, whose prices are all zero, named in zero_price_tariffs
# in operators/amey_ev_charging.yaml (ADR 0038).
AMEY_ZERO_TARIFFS = {
    "e464bf13-3a88-42a8-b76c-bca7ca9adc62",
}
# Urban Fox's tariffs whose prices are all zero, named in zero_price_tariffs in
# operators/urban_fox.yaml (ADR 0022).
URBAN_FOX_ZERO_TARIFFS = {
    "0ae8884b-6a09-4e85-be2f-be25d078fe76",
    "11a3a07a-7203-4b3c-8012-09fbae3d6df9",
    "26ce229c-f5e0-4ac1-9cdf-275b8a95961e",
    "381fff54-3687-4aa3-b328-bfcdd76ced11",
    "417d44eb-f56a-469d-a556-168acdce5a51",
    "4c7f1ebc-142b-4bd9-a206-06851db03e0f",
    "7346e3f9-4af4-45de-91ca-e9b0bec04ac0",
    "74aa4c53-3e50-44d1-9a3b-eb3c796f72aa",
}
# Location ids an operator publishes, named in swapped_coordinates.sign_missing (ADR 0013,
# amended 23 October 2026): Kiln Farm Station in operators/bright_green.yaml.
PUBLISHED_LOCATION_IDS = {
    "4cbfa56a-07da-4cf1-90be-8277667b4158",
}
# EVSE uids an operator publishes, named in excluded_locations (ADR 0021, amended 29 October
# 2026): the test charger at Norwood Hall Hotel in operators/roam.yaml.
PUBLISHED_EVSE_UIDS = {
    "c008d1ad-292b-4971-813f-18db2e053775",
}
KEY_LIKE_ALLOWED = {
    "https://www.contractsfinder.service.gov.uk/Notice/9b22d88e-38ba-4055-8e0e-84c58a196aa0",
    "https://www.contractsfinder.service.gov.uk/Notice/Attachment/3f6da4fd-2533-4289-a49e-ebad9a25c086",
    # Northern Ireland's place names on data.gov.uk (ADR 0044).
    "https://www.data.gov.uk/dataset/4ad70f94-c874-452c-94ee-2b2c39f57006",
    *PUBLISHED_FEED_ADDRESSES,
    *PUBLISHED_RECORD_IDS,
    *PUBLISHED_LOCATION_IDS,
    *PUBLISHED_EVSE_UIDS,
    *URBAN_FOX_ZERO_TARIFFS,
    *AMEY_ZERO_TARIFFS,
}
# RFC 9116 fields, plus CSAF and Bug-Bounty, which IANA's registry added later.
RFC_9116_FIELDS = {
    "Acknowledgments",
    "Bug-Bounty",
    "Canonical",
    "Contact",
    "CSAF",
    "Encryption",
    "Expires",
    "Hiring",
    "Policy",
    "Preferred-Languages",
}


def security_txt_fields() -> list[tuple[str, str]]:
    fields = []
    for line in SECURITY_TXT.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name, separator, value = line.partition(": ")
        assert separator, f"not a field line: {line!r}"
        fields.append((name, value.strip()))
    return fields


def test_security_txt_has_only_rfc_9116_fields():
    names = [name for name, _ in security_txt_fields()]
    assert set(names) <= RFC_9116_FIELDS
    assert names.count("Expires") == 1
    assert names.count("Contact") >= 1


def test_security_txt_is_small_plain_utf8_with_https_links():
    raw = SECURITY_TXT.read_bytes()
    raw.decode("utf-8")
    assert len(raw) < 32 * 1024 and len(raw.splitlines()) < 1000  # RFC 9116 section 5.4
    for name, value in security_txt_fields():
        assert len(value) < 2048
        if name in {"Contact", "Policy", "Canonical", "Acknowledgments", "Hiring"}:
            assert value.startswith(("https://", "mailto:", "tel:")), name


def test_security_txt_points_at_this_repository():
    fields = security_txt_fields()
    assert [value for name, value in fields if name == "Contact"] == [REPORT_URL, POLICY_URL]
    assert dict(fields)["Policy"] == POLICY_URL


def test_security_txt_has_not_expired_and_is_less_than_a_year_ahead():
    expires = datetime.fromisoformat(dict(security_txt_fields())["Expires"])
    now = datetime.now(UTC)
    assert expires - now > timedelta(days=30), (
        "site/.well-known/security.txt expires soon: set Expires to a date under a year ahead"
    )
    assert expires - now < timedelta(days=366), "RFC 9116 recommends Expires under a year ahead"


def test_security_policy_explains_private_reporting():
    policy = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Report a vulnerability" in policy
    assert "privately" in policy


def test_issue_forms_point_security_reports_to_the_private_route():
    config = yaml.safe_load((ROOT / ".github" / "ISSUE_TEMPLATE" / "config.yml").read_text())
    assert [link["url"] for link in config["contact_links"]] == [REPORT_URL]
    assert config["blank_issues_enabled"] is False, "every issue should start from a form"


def test_issue_forms_warn_that_issues_are_public():
    for path in (ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.yml"):
        if path.name == "config.yml":
            continue
        form = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert {"name", "description", "body"} <= set(form), path.name
        text = path.read_text(encoding="utf-8")
        assert "Issues are public" in text, path.name
        checkboxes = [item for item in form["body"] if item["type"] == "checkboxes"]
        assert checkboxes and all(
            option.get("required") for box in checkboxes for option in box["attributes"]["options"]
        ), path.name


def tracked_files() -> list[str]:
    try:
        listing = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [name for name in listing.decode("utf-8").split("\0") if name]


def test_no_tracked_file_contains_a_key_like_value():
    found = []
    for name in tracked_files():
        if name.startswith(KEY_SCAN_SKIPPED):
            continue
        try:
            text = (ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        for allowed in KEY_LIKE_ALLOWED:
            text = text.replace(allowed, "")
        found += [f"{name}: {match.group(0)[:8]}..." for match in KEY_LIKE.finditer(text)]
    assert not found, "key-like values found; keep keys in GitHub Actions secrets"

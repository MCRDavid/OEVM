"""Tests for the operator registry: the YAML schema rules, the loader and the seed files."""

import datetime as dt
import re
from pathlib import Path
from typing import get_args

import pytest
import yaml
from pydantic import ValidationError

from pipeline import registry
from schema.operator import ENGAGEMENT_LABELS, EngagementStatus, OperatorConfig
from tests.test_security_files import (
    AMEY_ZERO_TARIFFS,
    PUBLISHED_EVSE_UIDS,
    PUBLISHED_FEED_ADDRESSES,
    PUBLISHED_LOCATION_IDS,
    PUBLISHED_RECORD_IDS,
    URBAN_FOX_ZERO_TARIFFS,
)

OPERATORS_DIR = Path(__file__).resolve().parent.parent / "operators"
SEED_IDS = {
    "aldi",
    "alfa_power",
    "allego",
    "amey_ev_charging",
    "apcoa",
    "applegreen_electric",
    "arnold_clark_charge",
    "asda_express_electric",
    "be_ev",
    "believ",
    "blink_charging_uk",
    "bp_pulse",
    "bright_green",
    "charge_my_street",
    "chargeplace_scotland",
    "chargepoint",
    "chargy",
    "citicharge",
    "clenergy_ev",
    "community_by_shell_recharge",
    "connected_kerb",
    "connekt",
    "dragon_charging",
    "drax_energy_solutions",
    "drax_group",
    "drax_ista",
    "duracell_charge",
    "dv8",
    "e_on_drive",
    "easygo",
    "electric_blue",
    "electroad",
    "elmtronics",
    "energyforce",
    "enfield_council",
    "esb_ecars",
    "esb_energy",
    "ev_point",
    "ev_smart",
    "evcp_solutions",
    "evolo",
    "evology_charging",
    "evolt",
    "evyve",
    "ez_charge",
    "ezo",
    "fastned",
    "first_charge",
    "for_ev",
    "forward_ev",
    "geniepoint",
    "gensource",
    "gfx_gb_drax",
    "giga_power",
    "globe_ev",
    "go_zero",
    "greenpoint_ev",
    "gridserve",
    "hubsta",
    "instavolt",
    "ionity",
    "joju",
    "jolt",
    "leap24",
    "liberty_charge",
    "lidl",
    "maxol",
    "mer_uk",
    "mfg_ev_power",
    "milence",
    "monta",
    "moto_charge",
    "myevs",
    "ncp",
    "octopus_electroverse",
    "osprey",
    "parkrecharge",
    "plug_charging",
    "plug_n_go",
    "pod",
    "pogo_charge",
    "pretium_ev_charging",
    "q_park_recharge",
    "qwello",
    "raw_charging",
    "roam",
    "rontec_charge",
    "saba_parking",
    "scottishpower_recharge",
    "shell_recharge",
    "smart_charge",
    "source_ev",
    "southampton_apartment_hotels",
    "sprint",
    "tesla",
    "three_ti",
    "totalenergies",
    "travis_perkins",
    "trojan_energy",
    "ubitricity",
    "urban_fox",
    "voltempo",
    "volvo",
    "wattif",
    "wattstop",
    "wccc_edgbaston",
    "weev",
    "wenea",
    "west_suffolk_council",
    "yourparkingspace",
    "zapgo",
    "zest",
}
UUID_LIKE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
# Fake values for tests that check credentials are rejected. None of them is a real secret.
FAKE_URL_WITH_PASSWORD = "https://user:pass@example.invalid/ocpi"  # pragma: allowlist secret
EXAMPLE_NAME = "EXAMPLE_TOKEN"
RESERVED_NAME = "GITHUB_TOKEN"


CHECKED_LICENCE = {"name": "OGL-3.0", "basis": "Checked for this test.", "checked": "2026-10-07"}


CLIENT_CREDENTIALS = {
    "method": "client_credentials",
    "name": "Authorization",
    "scheme": "Bearer",
    "secret_name": "EXAMPLE_CLIENT_SECRET",  # pragma: allowlist secret
    "client_id_secret_name": "EXAMPLE_CLIENT_ID",
    "token_url": "https://example.invalid/auth/token",
}

BASIC = {
    "method": "basic",
    "secret_name": "EXAMPLE_PASSWORD",  # pragma: allowlist secret
    "username_secret_name": "EXAMPLE_USERNAME",  # pragma: allowlist secret
}


def minimal(**overrides) -> dict:
    """The smallest valid operator: nothing known, not enabled."""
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
        "engagement": {"status": "unknown"},
        "enabled": False,
    }
    data.update(overrides)
    return data


def enabled_open(**overrides) -> dict:
    """A valid enabled operator with an anonymous feed."""
    data = minimal(
        adapter="ocpi_221",
        base_url="https://example.invalid/ocpi",
        auth={"method": "none"},
        attribution="Contains data from Example Operator.",
        licence=CHECKED_LICENCE,
        enabled=True,
    )
    data.update(overrides)
    return data


def write_operator(directory: Path, data: dict, name: str | None = None) -> Path:
    path = directory / (name or f"{data['id']}.yaml")
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


# The seed files


def test_seed_registry_is_valid_and_complete():
    operators = registry.load_registry(OPERATORS_DIR)
    assert set(operators) == SEED_IDS


def test_template_is_valid_and_disabled():
    data = yaml.safe_load((OPERATORS_DIR / "_template.yaml").read_text(encoding="utf-8"))
    config = OperatorConfig.model_validate(data)
    assert config.enabled is False


def test_operator_files_contain_no_key_like_values():
    allowed = PUBLISHED_FEED_ADDRESSES | PUBLISHED_RECORD_IDS | PUBLISHED_LOCATION_IDS
    allowed |= PUBLISHED_EVSE_UIDS
    for path in sorted(OPERATORS_DIR.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        for published in allowed | URBAN_FOX_ZERO_TARIFFS | AMEY_ZERO_TARIFFS:
            text = text.replace(published, "")
        assert not UUID_LIKE.search(text), path.name


def test_cli_validate_succeeds_on_seed_registry(capsys):
    assert registry.main(["--validate"]) == 0
    assert "Operator registry is valid: 112 operators" in capsys.readouterr().out


def test_cli_without_validate_prints_help(capsys):
    assert registry.main([]) == 2
    assert "--validate" in capsys.readouterr().out


def test_every_engagement_status_has_a_neutral_label():
    assert set(ENGAGEMENT_LABELS) == set(get_args(EngagementStatus))


# Schema rules


def test_minimal_and_enabled_examples_are_valid():
    OperatorConfig.model_validate(minimal())
    OperatorConfig.model_validate(enabled_open())


@pytest.mark.parametrize(
    "data",
    [
        minimal(base_url="https://example.invalid/ocpi?apiKey=abc"),
        minimal(
            endpoints={
                "locations": {
                    "url": "https://example.invalid/locations?token=abc",
                    "status": "documented",
                }
            }
        ),
        minimal(base_url=FAKE_URL_WITH_PASSWORD),
        minimal(sources=[{"url": "https://example.invalid/?access_token=abc"}]),
        minimal(auth={"method": "none", "secret_name": EXAMPLE_NAME}),
        minimal(auth={"method": "header", "name": "x-key"}),
        minimal(auth={"method": "query_param", "secret_name": EXAMPLE_NAME}),
        minimal(auth={"method": "header", "name": "x-key", "secret_name": EXAMPLE_NAME.lower()}),
        minimal(auth={"method": "header", "name": "x-key", "secret_name": RESERVED_NAME}),
        enabled_open(adapter="unknown"),
        enabled_open(base_url="unknown"),
        enabled_open(auth={"method": "unknown"}),
        enabled_open(auth={"method": "header", "name": "unknown", "secret_name": EXAMPLE_NAME}),
        enabled_open(attribution=None),
        enabled_open(licence=None),
        enabled_open(licence={**CHECKED_LICENCE, "checked": "unknown"}),
        enabled_open(licence={**CHECKED_LICENCE, "name": "unknown"}),
        minimal(licence={"name": "OGL-3.0", "checked": "2026-10-07"}),
        minimal(engagement={"status": "open_anonymous"}),
        minimal(
            engagement={
                "status": "requested_no_reply",
                "evidence": [{"date": "2026-10-01", "file": "evidence/example_operator/a.md"}],
            }
        ),
        minimal(access_requested="2026-10-02", access_granted="2026-10-01"),
        minimal(engagement={"status": "open_anonymous", "evidence": [{"date": "unknown"}]}),
        minimal(
            engagement={
                "status": "unknown",
                "evidence": [{"date": "6 October", "url": "https://example.invalid"}],
            }
        ),
        minimal(id="osm"),
        minimal(id="Example-Operator"),
        minimal(ocpi_party_id="cg"),
        minimal(ocpi_country_code="GBR"),
        minimal(adapter="ocpi"),
        minimal(cors=True),
        minimal(typo_field=1),
        minimal(
            findings=[{"date": "2026-10-07", "kind": "data_quality", "summary": "It is illegal."}]
        ),
        minimal(notes="The operator is in breach of the rules."),
        minimal(
            findings=[
                {"date": "2026-10-07", "kind": "data_quality", "summary": "x", "status": "resolved"}
            ]
        ),
        minimal(findings=[{"date": "2026-10-07", "kind": "gossip", "summary": "x"}]),
        minimal(findings=[{"date": "unknown", "kind": "access", "summary": "x"}]),
        minimal(
            rate_limit={
                "min_seconds_between_requests": 2,
                "limits": [
                    {
                        "publisher": "Example Operator",
                        "requests": 30,
                        "per_seconds": 3600,
                        "quote": "30 requests per 1 hour",
                        "source_url": "https://example.invalid/terms",
                        "checked": "2026-10-07",
                    }
                ],
            }
        ),
        minimal(rate_limit={"min_seconds_between_requests": 0.5}),
        minimal(
            rate_limit={
                "min_seconds_between_requests": 200,
                "limits": [
                    {
                        "requests": 30,
                        "per_seconds": 3600,
                        "quote": "30 requests per 1 hour",
                        "source_url": "https://example.invalid/terms",
                        "checked": "2026-10-07",
                    }
                ],
            }
        ),
        minimal(
            auth={"method": "header", "name": "x-api-key", "secret_name": EXAMPLE_NAME},
            base_url="http://example.invalid/ocpi",
        ),
        minimal(
            auth={"method": "query_param", "name": "apiKey", "secret_name": EXAMPLE_NAME},
            endpoints={
                "locations": {"url": "http://example.invalid/locations", "status": "documented"}
            },
        ),
        minimal(auth={**CLIENT_CREDENTIALS, "token_url": None}),
        minimal(auth={**CLIENT_CREDENTIALS, "client_id_secret_name": None}),
        minimal(auth={**CLIENT_CREDENTIALS, "token_url": "http://example.invalid/token"}),
        minimal(auth={**CLIENT_CREDENTIALS, "client_id_secret_name": "EXAMPLE_CLIENT_SECRET"}),
        minimal(
            auth={
                "method": "header",
                "name": "x-key",
                "secret_name": EXAMPLE_NAME,
                "token_url": "https://example.invalid/token",
            }
        ),
        minimal(auth={**CLIENT_CREDENTIALS, "client_id_secret_name": RESERVED_NAME}),
        minimal(auth={**BASIC, "username_secret_name": None}),
        minimal(auth={**BASIC, "secret_name": None}),
        minimal(auth={**BASIC, "username_secret_name": BASIC["secret_name"]}),
        minimal(auth={**BASIC, "name": "Authorization"}),
        minimal(auth={**BASIC, "scheme": "Basic"}),
        minimal(auth={**BASIC, "username_secret_name": RESERVED_NAME}),
        minimal(
            auth={"method": "header", "name": "x-key", "secret_name": EXAMPLE_NAME}
            | {"username_secret_name": BASIC["username_secret_name"]}
        ),
        minimal(auth=BASIC, base_url="http://example.invalid/ocpi"),
    ],
    ids=[
        "key-in-base-url",
        "token-in-endpoint",
        "password-in-url",
        "token-in-source-url",
        "secret-with-no-auth",
        "header-without-secret",
        "query-param-without-name",
        "lower-case-secret-name",
        "reserved-secret-prefix",
        "enabled-without-adapter",
        "enabled-without-url",
        "enabled-with-unknown-auth",
        "enabled-with-unknown-header-name",
        "enabled-without-attribution",
        "enabled-without-licence",
        "enabled-with-unchecked-licence",
        "enabled-with-unknown-licence",
        "licence-without-basis",
        "status-without-evidence",
        "no-reply-without-request-date",
        "granted-before-requested",
        "evidence-without-url-or-file",
        "evidence-with-bad-date",
        "reserved-id",
        "bad-id",
        "bad-party-id",
        "bad-country-code",
        "unknown-adapter",
        "yaml-yes-instead-of-value",
        "unknown-field",
        "accusatory-finding",
        "accusatory-notes",
        "resolved-without-date",
        "unknown-finding-kind",
        "finding-without-date",
        "gap-breaks-published-limit",
        "gap-below-project-minimum",
        "limit-without-publisher",
        "key-over-plain-http-base-url",
        "key-over-plain-http-endpoint",
        "client-credentials-without-token-url",
        "client-credentials-without-client-id",
        "client-credentials-token-over-plain-http",
        "client-id-and-secret-in-one-secret",
        "token-url-without-client-credentials",
        "client-id-with-reserved-prefix",
        "basic-without-username",
        "basic-without-password",
        "basic-username-and-password-in-one-secret",
        "basic-with-a-header-name",
        "basic-with-a-scheme",
        "basic-username-with-reserved-prefix",
        "username-without-basic",
        "basic-over-plain-http",
    ],
)
def test_invalid_operator_configs_are_rejected(data):
    with pytest.raises(ValidationError):
        OperatorConfig.model_validate(data)


def test_client_credentials_name_both_secrets():
    config = OperatorConfig.model_validate(minimal(auth=CLIENT_CREDENTIALS))
    assert config.auth.secret_names == ("EXAMPLE_CLIENT_ID", "EXAMPLE_CLIENT_SECRET")
    header = OperatorConfig.model_validate(
        minimal(auth={"method": "header", "name": "x-key", "secret_name": EXAMPLE_NAME})
    )
    assert header.auth.secret_names == (EXAMPLE_NAME,)


def test_basic_auth_names_both_secrets():
    config = OperatorConfig.model_validate(minimal(auth=BASIC))
    assert config.auth.secret_names == ("EXAMPLE_USERNAME", "EXAMPLE_PASSWORD")


# Loader


def test_loader_reports_id_not_matching_file_name(tmp_path):
    write_operator(tmp_path, minimal(), name="something_else.yaml")
    with pytest.raises(registry.RegistryError, match="must match the file name"):
        registry.load_registry(tmp_path)


def test_loader_rejects_yml_extension(tmp_path):
    write_operator(tmp_path, minimal())
    write_operator(tmp_path, minimal(id="other"), name="other.yml")
    with pytest.raises(registry.RegistryError, match=r"rename to \.yaml"):
        registry.load_registry(tmp_path)


def test_loader_reports_broken_yaml(tmp_path):
    (tmp_path / "broken.yaml").write_text("id: [unclosed\n", encoding="utf-8")
    with pytest.raises(registry.RegistryError, match=r"broken\.yaml"):
        registry.load_registry(tmp_path)


def test_loader_reports_empty_directory(tmp_path):
    with pytest.raises(registry.RegistryError, match="no operator files"):
        registry.load_registry(tmp_path)


def test_loader_ignores_underscore_files(tmp_path):
    write_operator(tmp_path, minimal())
    (tmp_path / "_notes.yaml").write_text("not: an operator\n", encoding="utf-8")
    assert set(registry.load_registry(tmp_path)) == {"example_operator"}


def test_loader_checks_evidence_files_exist(tmp_path):
    operators_dir = tmp_path / "operators"
    operators_dir.mkdir()
    evidence = {"date": "2026-10-06", "file": "evidence/example_operator/reply.md"}
    write_operator(
        operators_dir,
        minimal(engagement={"status": "key_on_request", "evidence": [evidence]}),
    )
    with pytest.raises(registry.RegistryError, match="does not exist"):
        registry.load_registry(operators_dir)

    saved = tmp_path / "evidence" / "example_operator" / "reply.md"
    saved.parent.mkdir(parents=True)
    saved.write_text("Dated summary of the reply.\n", encoding="utf-8")
    assert "example_operator" in registry.load_registry(operators_dir)


def test_loader_rejects_evidence_in_another_operators_folder(tmp_path):
    evidence = {"date": "2026-10-06", "file": "evidence/someone_else/reply.md"}
    write_operator(
        tmp_path, minimal(engagement={"status": "key_on_request", "evidence": [evidence]})
    )
    with pytest.raises(registry.RegistryError, match="must be under evidence/example_operator/"):
        registry.load_registry(tmp_path)


def test_cli_validate_fails_on_invalid_registry(tmp_path, capsys):
    write_operator(tmp_path, minimal(enabled=True))
    assert registry.main(["--validate", "--dir", str(tmp_path)]) == 1
    assert "NOT valid" in capsys.readouterr().err


def test_undated_evidence_produces_a_warning():
    config = OperatorConfig.model_validate(
        minimal(
            engagement={
                "status": "open_shared_key",
                "evidence": [{"date": "unknown", "url": "https://example.invalid/help"}],
            }
        )
    )
    assert registry.warnings_for(config) == [
        "example_operator: evidence https://example.invalid/help has no date; add the date checked",
        "example_operator: no dated status yet; record a page_checked or feed_searched entry "
        "in engagement.log",
    ]


def test_resolved_finding_with_date_is_valid():
    OperatorConfig.model_validate(
        minimal(
            findings=[
                {
                    "date": "2026-10-01",
                    "kind": "data_quality",
                    "summary": "Prices were missing.",
                    "status": "resolved",
                    "resolved_date": "2026-10-07",
                }
            ]
        )
    )


# The engagement log

REQUEST = {
    "date": "2026-10-01",
    "action": "request_sent",
    "channel": "web_form",
    "summary": "Requested access through the operator's form.",
}
REPLY = {
    "date": "2026-10-05",
    "action": "reply_received",
    "channel": "email",
    "summary": "The operator replied that the request is being reviewed.",
    "evidence_file": "evidence/example_operator/2026-10-05-reply.md",
}
GRANTED = {
    "date": "2026-10-08",
    "action": "key_granted",
    "channel": "email",
    "summary": "A key was issued.",
    "evidence_file": "evidence/example_operator/2026-10-08-key.md",
}


def test_a_complete_log_is_valid():
    OperatorConfig.model_validate(
        minimal(
            engagement={"status": "key_on_request", "log": [REQUEST, REPLY, GRANTED]},
            access_requested="2026-10-01",
            access_granted="2026-10-08",
        )
    )
    OperatorConfig.model_validate(
        minimal(
            engagement={"status": "requested_awaiting_decision", "log": [REQUEST, REPLY]},
            access_requested="2026-10-01",
        )
    )


@pytest.mark.parametrize(
    "data",
    [
        minimal(engagement={"status": "requested_no_reply", "log": [REQUEST]}),
        minimal(
            engagement={"status": "requested_no_reply", "log": [REQUEST, REPLY]},
            access_requested="2026-10-01",
        ),
        minimal(
            engagement={
                "status": "requested_no_reply",
                "log": [
                    REQUEST,
                    REPLY,
                    {**REQUEST, "date": "2026-10-06", "action": "follow_up_sent"},
                ],
            },
            access_requested="2026-10-01",
        ),
        minimal(engagement={"status": "unknown", "log": [REPLY, REQUEST]}),
        minimal(engagement={"status": "unknown", "log": [{**REQUEST, "channel": None}]}),
        minimal(
            engagement={"status": "unknown", "log": [{**REPLY, "evidence_file": None}]},
        ),
        minimal(
            engagement={
                "status": "request_declined",
                "log": [{**REPLY, "action": "request_declined"}],
            }
        ),
        minimal(engagement={"status": "request_declined", "log": [REPLY]}),
        minimal(
            engagement={
                "status": "unknown",
                "log": [{**REQUEST, "summary": "Wrote to opendata@example.invalid for a key."}],
            }
        ),
        minimal(
            engagement={
                "status": "unknown",
                "log": [{**REQUEST, "summary": "The operator is in breach of the rules."}],
            }
        ),
        minimal(engagement={"status": "unknown", "log": [REQUEST]}),
        minimal(access_requested="2026-10-01"),
        minimal(
            engagement={"status": "unknown", "log": [REQUEST, GRANTED]},
            access_requested="2026-10-01",
        ),
        minimal(engagement={"status": "unknown", "log": [{**REQUEST, "date": "unknown"}]}),
        minimal(engagement={"status": "unknown", "log": [{**REQUEST, "action": "chased"}]}),
    ],
    ids=[
        "no-reply-without-access-requested",
        "no-reply-after-a-reply",
        "no-reply-after-a-reply-and-follow-up",
        "log-out-of-order",
        "request-without-channel",
        "reply-without-evidence",
        "decline-without-quote",
        "declined-status-without-decline",
        "email-address-in-summary",
        "accusatory-summary",
        "request-without-access-requested",
        "access-requested-without-request",
        "key-without-access-granted",
        "undated-step",
        "unknown-action",
    ],
)
def test_invalid_engagement_logs_are_rejected(data):
    with pytest.raises(ValidationError):
        OperatorConfig.model_validate(data)


def test_loader_checks_log_evidence_files_exist(tmp_path):
    operators_dir = tmp_path / "operators"
    operators_dir.mkdir()
    write_operator(
        operators_dir,
        minimal(
            engagement={"status": "requested_awaiting_decision", "log": [REQUEST, REPLY]},
            access_requested="2026-10-01",
        ),
    )
    with pytest.raises(registry.RegistryError, match=r"2026-10-05-reply\.md does not exist"):
        registry.load_registry(operators_dir)
    saved = tmp_path / REPLY["evidence_file"]
    saved.parent.mkdir(parents=True)
    saved.write_text("Dated summary of the reply.\n", encoding="utf-8")
    assert "example_operator" in registry.load_registry(operators_dir)


def test_validator_suggests_a_follow_up_after_two_weeks():
    config = OperatorConfig.model_validate(
        minimal(
            engagement={"status": "requested_no_reply", "log": [REQUEST]},
            access_requested="2026-10-01",
        )
    )
    assert registry.warnings_for(config, today=dt.date(2026, 10, 14)) == []
    assert registry.warnings_for(config, today=dt.date(2026, 10, 15)) == [
        "example_operator: no reply recorded 14 days after the 2026-10-01 request sent; "
        "consider a follow-up"
    ]


def test_seed_operators_without_a_dated_status_are_flagged():
    for config in registry.load_registry().values():
        undated = config.engagement.as_of is None
        assert undated == any("no dated status yet" in w for w in registry.warnings_for(config)), (
            config.id
        )


def test_a_repeated_same_day_request_counts_from_its_own_position():
    reply = {**REPLY, "date": "2026-10-01"}
    config = OperatorConfig.model_validate(
        minimal(
            engagement={"status": "requested_awaiting_decision", "log": [REQUEST, reply, REQUEST]},
            access_requested="2026-10-01",
        )
    )
    assert config.engagement.awaiting_reply()


# Tariffs from a related operator's feed (ADR 0020)

RELATED = {
    "decided": "2026-10-10",
    "basis": "Both networks are run by one company and publish from one host.",
    "evidence_url": "https://example.invalid/terms",
}


@pytest.mark.parametrize(
    "operators",
    [[], ["Other"], ["other", "other"], ["example_operator"]],
    ids=["none", "not-an-id", "named-twice", "itself"],
)
def test_a_tariffs_from_decision_needs_other_operator_ids(operators):
    with pytest.raises(ValidationError):
        OperatorConfig.model_validate(
            enabled_open(tariffs_from={**RELATED, "operators": operators})
        )


def test_tariffs_from_may_name_an_operator_on_the_same_host(tmp_path):
    write_operator(tmp_path, enabled_open(tariffs_from={**RELATED, "operators": ["other"]}))
    other = enabled_open(
        id="other",
        base_url="unknown",
        endpoints={
            "tariffs": {"url": "https://example.invalid/other/tariffs", "status": "documented"}
        },
    )
    write_operator(tmp_path, other)
    operators = registry.load_registry(tmp_path)
    assert operators["example_operator"].tariffs_from.operators == ["other"]
    assert "example_operator (from other)" in registry.summary(operators)


def test_tariffs_from_cannot_name_an_unknown_operator(tmp_path):
    write_operator(tmp_path, enabled_open(tariffs_from={**RELATED, "operators": ["other"]}))
    with pytest.raises(registry.RegistryError, match="unknown operator 'other'"):
        registry.load_registry(tmp_path)


def test_tariffs_from_cannot_name_an_operator_on_another_host(tmp_path):
    write_operator(tmp_path, enabled_open(tariffs_from={**RELATED, "operators": ["other"]}))
    write_operator(tmp_path, enabled_open(id="other", base_url="https://other.invalid/ocpi"))
    with pytest.raises(registry.RegistryError, match="not on the same host"):
        registry.load_registry(tmp_path)


def test_only_the_smartcharging_networks_carry_a_tariffs_from_decision():
    operators = registry.load_registry(OPERATORS_DIR)
    decisions = {i: c.tariffs_from.operators for i, c in operators.items() if c.tariffs_from}
    assert decisions == {
        "chargeplace_scotland": ["evolt"],
        "evolt": ["chargeplace_scotland"],
        "pogo_charge": ["evolt"],
    }


# Zero-price tariffs the owner does not show as free (ADR 0022)

ZERO = {
    "decided": "2026-10-11",
    "basis": "The tariff's description says it is a test.",
    "evidence_url": "https://example.invalid/tariffs",
}


@pytest.mark.parametrize(
    "tariff_ids",
    [[], ["T1", "T1"], ["has space"], ["x" * 37]],
    ids=["none", "named-twice", "not-an-id", "too-long"],
)
def test_a_zero_price_tariffs_decision_needs_ocpi_tariff_ids(tariff_ids):
    with pytest.raises(ValidationError):
        OperatorConfig.model_validate(
            enabled_open(zero_price_tariffs={**ZERO, "tariff_ids": tariff_ids})
        )


# VAT added where a feed gives none (ADR 0003, amended 22 October 2026)

VAT = {
    "decided": "2026-10-22",
    "basis": "Each feed price is the operator's own page price less 20%.",
    "evidence_url": "https://example.invalid/tariffs",
}


@pytest.mark.parametrize("rate", [None, 0, -20, 120], ids=["missing", "zero", "negative", "over"])
def test_a_vat_decision_needs_a_rate_above_zero_and_up_to_100(rate):
    decision = {**VAT} if rate is None else {**VAT, "add_percent": rate}
    with pytest.raises(ValidationError):
        OperatorConfig.model_validate(enabled_open(vat_not_stated=decision))


def test_only_the_operators_the_owner_named_carry_a_vat_decision_at_20_percent():
    operators = registry.load_registry(OPERATORS_DIR)
    decisions = {
        i: (str(c.vat_not_stated.decided), c.vat_not_stated.add_percent)
        for i, c in operators.items()
        if c.vat_not_stated
    }
    assert decisions == {
        "chargy": ("2026-10-22", 20),
        "clenergy_ev": ("2026-10-22", 20),
        "globe_ev": ("2026-10-23", 20),
        "roam": ("2026-10-26", 20),
        # Eco-Movement networks whose prices give no VAT rate (owner's decision, 29 Oct 2026).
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
        # Checked against Tesla's app prices (owner's decision, 1 Dec 2026).
        "tesla": ("2026-12-01", 20),
        # Checked against EZO's Scotland tariff page (owner's decision, 1 Dec 2026).
        "ezo": ("2026-12-01", 20),
    }


def test_only_the_operators_the_owner_named_read_their_stated_vat_as_in_their_prices():
    operators = registry.load_registry(OPERATORS_DIR)
    decided = {i: str(c.vat_in_price.decided) for i, c in operators.items() if c.vat_in_price}
    assert decided == {
        "bright_green": "2026-10-23",
        "esb_ecars": "2026-10-29",
        "esb_energy": "2026-10-29",
    }


def test_only_qwello_reads_prices_with_no_vat_figure_as_including_vat():
    operators = registry.load_registry(OPERATORS_DIR)
    decided = {
        i: str(c.vat_unstated_in_price.decided)
        for i, c in operators.items()
        if c.vat_unstated_in_price
    }
    assert decided == {"qwello": "2026-12-02"}


def test_vat_unstated_in_price_cannot_be_recorded_with_another_vat_decision():
    feed = "https://example.invalid/tariffs"
    unstated = {"decided": "2026-12-02", "basis": "Operator's map.", "evidence_url": feed}
    in_price = {"decided": "2026-10-23", "basis": "Display prices.", "evidence_url": feed}
    not_stated = {
        "decided": "2026-10-23",
        "basis": "No rate given.",
        "evidence_url": feed,
        "add_percent": 20,
    }
    OperatorConfig.model_validate(enabled_open(vat_unstated_in_price=unstated))
    for other in ({"vat_in_price": in_price}, {"vat_not_stated": not_stated}):
        with pytest.raises(ValidationError, match="vat_unstated_in_price cannot be recorded"):
            OperatorConfig.model_validate(enabled_open(vat_unstated_in_price=unstated, **other))


def test_only_the_operators_the_owner_named_have_their_floor_levels_left_unread():
    operators = registry.load_registry(OPERATORS_DIR)
    decided = {
        i: str(c.floor_level_not_read.decided)
        for i, c in operators.items()
        if c.floor_level_not_read
    }
    assert decided == {"allego": "2026-10-30", "mfg_ev_power": "2026-10-30"}


def test_only_brightgreen_reads_plug_types_and_statuses_from_its_connectors():
    operators = registry.load_registry(OPERATORS_DIR)
    sockets = {i: str(c.socket_types.decided) for i, c in operators.items() if c.socket_types}
    statuses = {
        i: str(c.status_from_connectors.decided)
        for i, c in operators.items()
        if c.status_from_connectors
    }
    assert sockets == statuses == {"bright_green": "2026-10-30"}


def test_vat_in_price_and_vat_not_stated_cannot_both_be_recorded():
    feed = "https://example.invalid/tariffs"
    in_price = {"decided": "2026-10-23", "basis": "Display prices.", "evidence_url": feed}
    not_stated = {
        "decided": "2026-10-23",
        "basis": "No rate given.",
        "evidence_url": feed,
        "add_percent": 20,
    }
    OperatorConfig.model_validate(enabled_open(vat_in_price=in_price))
    with pytest.raises(ValidationError, match="cannot both be recorded"):
        OperatorConfig.model_validate(
            enabled_open(vat_in_price=in_price, vat_not_stated=not_stated)
        )


def test_a_named_missing_minus_sign_needs_a_uk_postcode_and_each_location_once():
    named = {"id": "loc-1", "name": "Somewhere", "postal_code": "MK11 3LW"}
    decision = {"decided": "2026-10-23", "basis": "Obvious mistakes.", "sign_missing": [named]}
    OperatorConfig.model_validate(enabled_open(swapped_coordinates=decision))
    for bad in (
        [{**named, "postal_code": "962 12"}],
        [named, {**named, "name": "Again"}],
    ):
        with pytest.raises(ValidationError):
            OperatorConfig.model_validate(
                enabled_open(swapped_coordinates={**decision, "sign_missing": bad})
            )


def test_only_roam_leaves_single_evses_off_and_names_them_exactly():
    operators = registry.load_registry(OPERATORS_DIR)
    named = {
        i: sorted(uid for item in c.excluded_locations.locations for uid in item.evse_uids)
        for i, c in operators.items()
        if c.excluded_locations and any(item.evse_uids for item in c.excluded_locations.locations)
    }
    assert named == {"roam": sorted(PUBLISHED_EVSE_UIDS)}


def test_only_the_owners_named_operators_carry_a_zero_price_tariffs_decision():
    operators = registry.load_registry(OPERATORS_DIR)
    decisions = {
        i: c.zero_price_tariffs.tariff_ids for i, c in operators.items() if c.zero_price_tariffs
    }
    assert decisions == {
        "amey_ev_charging": sorted(AMEY_ZERO_TARIFFS),
        "scottishpower_recharge": sorted(PUBLISHED_RECORD_IDS),
        "urban_fox": sorted(URBAN_FOX_ZERO_TARIFFS),
    }

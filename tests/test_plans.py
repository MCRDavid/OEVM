"""Tests for charging plan providers (schema/provider.py, pipeline/plans.py) and the
plan list the map loads (data/plans.json)."""

import copy
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from pipeline import publish, run
from pipeline.plans import PROVIDERS_DIR, ProvidersError, load_providers
from pipeline.pricing import plan_fee_text, plan_price_text
from pipeline.registry import load_registry
from schema import provider as schema_provider
from schema.provider import ProviderFile
from schema.published import PlansFile

WHEN = dt.datetime(2026, 10, 9, 4, 17, tzinfo=dt.UTC)
TEMPLATE = yaml.safe_load((PROVIDERS_DIR / "_template.yaml").read_text())


def provider(**changes) -> dict:
    data = copy.deepcopy(TEMPLATE)
    plan = changes.pop("plan", {})
    data["plans"][0].update(plan)
    data.update(changes)
    return data


def test_the_template_is_valid():
    ProviderFile.model_validate(TEMPLATE)


def test_plans_are_refused_when_the_terms_forbid_reuse():
    data = provider()
    data["terms"].update(reuse="forbidden", quote="You may not copy any content.")
    with pytest.raises(ValidationError, match="only be listed when the provider's terms"):
        ProviderFile.model_validate(data)
    data["plans"] = []
    ProviderFile.model_validate(data)


@pytest.mark.parametrize("reuse", ["forbidden", "personal_use_only"])
def test_a_restriction_needs_the_providers_own_words(reuse):
    data = provider(plans=[])
    data["terms"].update(reuse=reuse, quote=None)
    with pytest.raises(ValidationError, match="provider's own words"):
        ProviderFile.model_validate(data)


def test_attribution_needs_its_wording():
    data = provider()
    data["terms"].update(reuse="attribution", attribution=None)
    with pytest.raises(ValidationError, match="attribution wording"):
        ProviderFile.model_validate(data)


def test_a_plan_source_must_be_on_the_providers_own_site():
    data = provider(
        plan={"source": {**TEMPLATE["plans"][0]["source"], "url": "https://blog.example.org/x"}}
    )
    with pytest.raises(ValidationError, match="provider's own site"):
        ProviderFile.model_validate(data)
    sub = provider(
        plan={"source": {**TEMPLATE["plans"][0]["source"], "url": "https://help.example.com/x"}}
    )
    ProviderFile.model_validate(sub)


def test_a_plan_is_a_fixed_price_or_a_discount_never_both():
    with pytest.raises(ValidationError, match="not both"):
        ProviderFile.model_validate(provider(plan={"price_per_kwh": 0.39}))
    with pytest.raises(ValidationError, match="needs discount_of"):
        ProviderFile.model_validate(provider(plan={"discount_of": None}))
    fixed = provider(plan={"price_per_kwh": 0.39, "discount_percent": None, "discount_of": None})
    ProviderFile.model_validate(fixed)


def test_operator_ids_must_have_a_registry_file(tmp_path: Path):
    data = provider(plan={"operator_ids": ["nowhere"]})
    (tmp_path / "example.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(ProvidersError, match="names operator 'nowhere'"):
        load_providers(tmp_path, operator_ids={"jolt"})
    data["plans"][0]["operator_ids"] = ["jolt"]
    (tmp_path / "example.yaml").write_text(yaml.safe_dump(data))
    assert list(load_providers(tmp_path, operator_ids={"jolt"})) == ["example"]


def test_own_networks_must_have_a_registry_file(tmp_path: Path):
    data = provider(kind="operator", own_networks=["nowhere"])
    (tmp_path / "example.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(ProvidersError, match="own_networks names operator 'nowhere'"):
        load_providers(tmp_path, operator_ids={"jolt"})
    data["own_networks"] = ["jolt"]
    (tmp_path / "example.yaml").write_text(yaml.safe_dump(data))
    assert load_providers(tmp_path, operator_ids={"jolt"})["example"].own_networks == ["jolt"]


def test_own_networks_are_only_for_an_operators_own_provider_file():
    with pytest.raises(ValidationError, match="only for an operator's own provider file"):
        ProviderFile.model_validate(provider(kind="roaming", own_networks=["jolt"]))
    with pytest.raises(ValidationError, match="must not repeat"):
        ProviderFile.model_validate(provider(kind="operator", own_networks=["jolt", "jolt"]))


def test_the_file_name_must_match_the_id(tmp_path: Path):
    (tmp_path / "other.yaml").write_text(yaml.safe_dump(provider()))
    with pytest.raises(ProvidersError, match="must match the file name"):
        load_providers(tmp_path, operator_ids=set())


def test_every_committed_provider_file_is_valid():
    providers = load_providers()
    assert providers, "no provider files found"
    for item in providers.values():
        if item.terms.reuse in ("forbidden", "personal_use_only"):
            assert not item.plans


def test_plan_wording_never_turns_a_discount_into_a_price():
    assert plan_fee_text(None) == "Monthly fee not published"
    assert plan_fee_text(Decimal("0")) == "No monthly fee"
    assert plan_fee_text(Decimal("8.99")) == "£8.99 a month"
    assert plan_price_text(Decimal("0.39"), None, None, True) == "39p per kWh including VAT"
    assert plan_price_text(Decimal("0.39"), None, None, False) == "39p per kWh excluding VAT"
    assert plan_price_text(Decimal("0.59"), None, None, None) == "59p per kWh (VAT not stated)"
    assert (
        plan_price_text(None, Decimal("25"), "Electroverse's own price", None)
        == "25% off Electroverse's own price"
    )
    assert plan_price_text(None, None, None, None) == "Price per kWh not published"


def test_the_published_plan_list_matches_the_provider_files(tmp_path: Path):
    operators = load_registry()
    publish.publish(
        run.run_fixtures(operators), operators, tmp_path, mode="fixtures", generated_at=WHEN
    )
    blob = (tmp_path / "data" / "plans.json").read_bytes()
    plans = PlansFile.model_validate_json(blob).plans
    listed = {f"{p.id}.{plan.id}" for p in load_providers().values() for plan in p.plans}
    assert {plan.id for plan in plans} == listed
    for plan in plans:
        assert plan.ppk is None or plan.discount_percent is None
        # The map's label for a ticked plan is its fixed price including VAT, or nothing.
        assert (plan.label is None) == (plan.ppk is None)
    # Operators whose own terms keep their plans off the map are named, so the details of
    # their locations can say so (ADR 0016); operators whose plans are listed are not.
    withheld = PlansFile.model_validate_json(blob).withheld
    restricted = {
        item.name: item.own_networks
        for item in load_providers().values()
        if item.own_networks and item.terms.reuse in ("forbidden", "personal_use_only")
    }
    assert {entry.provider: entry.operator_ids for entry in withheld} == restricted
    ionity = next(entry for entry in withheld if entry.provider == "IONITY")
    assert ionity.operator_ids == ["ionity"]
    assert ionity.website.startswith("https://") and ionity.terms_url.startswith("https://")
    assert not {"Fastned", "Lidl GB"} & {entry.provider for entry in withheld}
    fastned = next(plan for plan in plans if plan.id == "fastned.fastned_standard")
    assert (fastned.ppk, fastned.label) == (79.0, "79p")
    # A plan that applies only at some times says so in its label.
    off_peak = next(plan for plan in plans if plan.id == "be_ev.be_ev_members_off_peak")
    assert (off_peak.ppk, off_peak.label, off_peak.only_at_some_times) == (49.0, "from 49p", True)
    assert not fastned.only_at_some_times
    # A price for some of a network's chargers only is compared and used for a label only
    # where the plan names those chargers' tariffs, as the map cannot tell them apart
    # otherwise (ADR 0016, amended 28 November 2026).
    lidl = {plan.id: plan for plan in plans if plan.id.startswith("lidl.")}
    assert {plan.price_text for plan in lidl.values()} == {
        "40p per kWh including VAT",
        "59p per kWh including VAT",
    }
    assert {i: (p.ppk, p.label, p.charger_tariffs) for i, p in lidl.items()} == {
        "lidl.lidl_plus_fast": (40.0, "40p", ["COM309"]),
        "lidl.lidl_plus_rapid": (59.0, "59p", ["COM311"]),
    }
    for plan in plans:
        if not plan.charger_tariffs:
            continue
        source = load_providers()[plan.id.split(".")[0]]
        own = next(p for p in source.plans if f"{source.id}.{p.id}" == plan.id)
        assert own.only_at_some_chargers
    # A plan for some chargers that does not name their tariffs stays out of the labels.
    polestar = next(plan for plan in plans if plan.id == "polestar_charge.polestar_charge_plus")
    assert (polestar.ppk, polestar.label, polestar.charger_tariffs) == (None, None, [])
    manifest = json.loads((tmp_path / "data" / "manifest.json").read_text())
    assert "data/plans.json" in {f["path"] for f in manifest["files"]}


def test_charger_tariffs_are_only_for_a_fixed_price_at_some_chargers():
    tariffs = {
        "tariff_ids": ["COM311"],
        "basis": "The feed's rapid tariff.",
        "checked": "2026-11-28",
    }
    fixed = {"price_per_kwh": 0.59, "discount_percent": None, "discount_of": None}
    ok = provider(plan={**fixed, "only_at_some_chargers": True, "charger_tariffs": tariffs})
    ProviderFile.model_validate(ok)
    every = provider(plan={**fixed, "only_at_some_chargers": False, "charger_tariffs": tariffs})
    with pytest.raises(ValidationError, match="only for a plan only_at_some_chargers"):
        ProviderFile.model_validate(every)
    discount = provider(plan={"only_at_some_chargers": True, "charger_tariffs": tariffs})
    with pytest.raises(ValidationError, match="fixed price per kWh"):
        ProviderFile.model_validate(discount)
    for bad in (["COM 311"], ["COM311", "COM311"], []):
        named = {**tariffs, "tariff_ids": bad}
        data = provider(plan={**fixed, "only_at_some_chargers": True, "charger_tariffs": named})
        with pytest.raises(ValidationError):
            ProviderFile.model_validate(data)


def test_a_plan_with_nothing_published_is_not_listed():
    empty = {"monthly_fee": None, "discount_percent": None, "discount_of": None}
    with pytest.raises(ValidationError, match="published fee, price or discount"):
        ProviderFile.model_validate(provider(plan=empty))


def test_plans_are_refused_when_the_terms_could_not_be_read():
    data = provider()
    data["terms"]["reuse"] = "not_read"
    with pytest.raises(ValidationError, match="only be listed when the provider's terms"):
        ProviderFile.model_validate(data)


def test_the_readme_tracks_every_provider_and_each_permission_request():
    readme = (PROVIDERS_DIR / "README.md").read_text(encoding="utf-8")
    listed, requests = readme.split("## Permission requests")
    for item in load_providers().values():
        row = f"| {item.name} (`{item.id}`) |"
        if item.terms.reuse in ("no_restriction_found", "attribution"):
            assert row in listed, f"{item.id} is missing from Listed providers"
        else:
            assert row in requests, f"{item.id} is missing from Permission requests"


CHEAPER = {
    "pay_by": "in the Example app",
    "cheaper_than": "paying by contactless",
    "needs_subscription": False,
    "conditions": None,
    "feed_check": "On 2026-11-15 the feed gave the contactless price at every charger.",
    "source": {
        "url": "https://example.com/pricing",
        "said": "Paying in the app costs less than paying by contactless.",
        "checked": "2026-11-15",
    },
}


def restricted(**changes) -> dict:
    data = provider(kind="operator", plans=[], own_networks=["jolt"])
    data["terms"].update(reuse="forbidden", quote="You may not copy any content.")
    data.update(changes)
    return data


def test_cheaper_direct_is_said_in_our_own_words_for_a_restricted_operator():
    entry = ProviderFile.model_validate(restricted(cheaper_direct=[CHEAPER])).cheaper_direct[0]
    out = publish.cheaper_out(entry)
    assert out.headline == "Cheaper in the Example app"
    assert out.text == "than paying by contactless. No subscription needed."
    assert (out.source_url, out.checked) == ("https://example.com/pricing", dt.date(2026, 11, 15))
    paid = dict(CHEAPER, needs_subscription=True, conditions="Lowest at night.")
    entry = ProviderFile.model_validate(restricted(cheaper_direct=[paid])).cheaper_direct[0]
    assert publish.cheaper_out(entry).text == (
        "than paying by contactless. A subscription fee applies. Lowest at night."
    )


@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("conditions", "48p at weekends."),
        ("conditions", "From £0.48 a kWh."),
        ("cheaper_than", "paying 85 pence by contactless"),
        ("said", "The app costs 0.48/kWh."),
        ("said", "The app costs 48.5p per kWh."),
    ],
)
def test_cheaper_direct_never_gives_a_price(field, text):
    entry = copy.deepcopy(CHEAPER)
    if field == "said":
        entry["source"]["said"] = text
    else:
        entry[field] = text
    with pytest.raises(ValidationError, match="gives no price"):
        ProviderFile.model_validate(restricted(cheaper_direct=[entry]))


def test_cheaper_direct_never_quotes_the_page():
    entry = copy.deepcopy(CHEAPER)
    entry["source"]["quote"] = "Download our app for our best prices."
    with pytest.raises(ValidationError, match="quote"):
        ProviderFile.model_validate(restricted(cheaper_direct=[entry]))


def test_cheaper_direct_is_only_for_restricted_operators_own_networks():
    with pytest.raises(ValidationError, match="list its plans with their prices instead"):
        data = restricted(cheaper_direct=[CHEAPER])
        data["terms"].update(reuse="no_restriction_found", quote=None)
        ProviderFile.model_validate(data)
    with pytest.raises(ValidationError, match="needs own_networks"):
        ProviderFile.model_validate(restricted(own_networks=[], cheaper_direct=[CHEAPER]))
    elsewhere = copy.deepcopy(CHEAPER)
    elsewhere["source"]["url"] = "https://comparison.example.org/prices"
    with pytest.raises(ValidationError, match="provider's own site"):
        ProviderFile.model_validate(restricted(cheaper_direct=[elsewhere]))


def test_the_plans_file_says_where_evyve_is_cheaper_in_its_app_without_a_price(tmp_path):
    operators = load_registry()
    publish.publish(
        run.run_fixtures(operators), operators, tmp_path, mode="fixtures", generated_at=WHEN
    )
    blob = (tmp_path / "data" / "plans.json").read_bytes()
    withheld = PlansFile.model_validate_json(blob).withheld
    evyve = next(entry for entry in withheld if entry.operator_ids == ["evyve"])
    [app] = evyve.cheaper
    assert app.headline == "Cheaper in the evyve app"
    assert app.only_where_dc and app.source_url == "https://evyve.co.uk/pricing/"
    assert "No subscription needed." in app.text
    # Each provider file's entries reach the plans file in order, and none gives a price.
    files = load_providers()
    for entry in withheld:
        provider = next(p for p in files.values() if p.name == entry.provider)
        assert [c.headline for c in entry.cheaper] == [
            f"Cheaper {c.pay_by}" for c in provider.cheaper_direct
        ]
        for item in entry.cheaper:
            assert not schema_provider.PRICE_IN_TEXT.search(item.headline + item.text)

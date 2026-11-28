"""Model for one charging plan provider file (providers/<id>.yaml).

A provider is anyone a driver can pay for charging through: a roaming app such as
Octopus Electroverse, or an operator's own app and subscriptions. Operator open data
feeds rarely say what a subscription costs, so each plan here is copied by hand from the
provider's own published page, with the page, an exact quote and the date it was read
(owner's decision, 9 October 2026: feed prices where they exist, plus a dated list from
providers' own pages).

Rules the model enforces:
- A plan is only kept when the provider's terms allow it to be reused: no restriction
  found, or reuse allowed with attribution. Providers whose terms forbid copying keep
  their file (so the check is recorded) but list no plans.
- Every plan has a source on the provider's own site, an exact quote and a date.
- Prices are in pounds and pence. A price or fee that is not published is left out
  (null), never estimated.
- A plan whose published figures disagree with another of the provider's own pages says
  so in needs_testing, and the map shows that note with it.
- A plan whose price is for some of a network's chargers only says so
  (only_at_some_chargers). Where the network's feed tells those chargers apart by tariff,
  charger_tariffs names the tariffs by exact OCPI id, and the map uses the price only at
  connectors that list one of them (owner's request, 28 November 2026; ADR 0016).
- An operator's own provider file names its networks in own_networks. Where its terms keep
  its plans off the map, the details of those networks' locations say so and point to its
  website (owner's request, 30 October 2026; ADR 0016).
- Where those terms keep its prices off the map but its own pages show that paying it
  directly (in its app, on its website, with a subscription) is cheaper than paying at the
  charger, cheaper_direct says so in this project's own words, with no figure and nothing
  quoted from the page: how to pay, what it is cheaper than and whether a subscription is
  needed, with the page and the date it was checked (owner's decisions, 15 November 2026;
  ADR 0034).
"""

import datetime as dt
import re
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator

from schema.operator import NeutralText, SafeUrl, _Model

ProviderId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_]*$")]
PlanId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_]*$")]
ProviderKind = Literal["roaming", "operator"]
Reuse = Literal["no_restriction_found", "attribution", "personal_use_only", "forbidden", "not_read"]
REUSABLE: tuple[str, ...] = ("no_restriction_found", "attribution")
Money = Annotated[Decimal, Field(ge=0, max_digits=8, decimal_places=4)]


class ProviderTerms(_Model):
    url: SafeUrl | None = Field(default=None, description="The provider's terms page.")
    reuse: Reuse = Field(description="What the terms say about copying or reusing content.")
    quote: str | None = Field(
        default=None,
        min_length=1,
        description="The clause on reuse, word for word, or null when none was found.",
    )
    attribution: NeutralText | None = Field(
        default=None, description="Wording to show when the terms ask for attribution."
    )
    checked: dt.date

    @model_validator(mode="after")
    def _check(self) -> "ProviderTerms":
        if self.reuse == "attribution" and not self.attribution:
            raise ValueError("terms that ask for attribution need the attribution wording")
        if self.reuse in ("personal_use_only", "forbidden") and not self.quote:
            raise ValueError("a restriction needs the provider's own words in quote")
        return self


class ChargerTariffs(_Model):
    """Which of a network's chargers a plan for some chargers only is for, named by the
    exact OCPI ids of the tariffs those chargers list in the network's own feed (owner's
    request, 28 November 2026; ADR 0016). Tariffs are never matched by name."""

    tariff_ids: list[str] = Field(
        min_length=1,
        description="Each tariff's OCPI id exactly as the feed of a network in operator_ids "
        "sends it (CiString(36)).",
    )
    basis: NeutralText = Field(
        description="How the provider's page and the feed show that the chargers listing "
        "these tariffs are the ones the plan's price is for."
    )
    checked: dt.date = Field(description="When the feed's tariffs were compared with the page.")

    @model_validator(mode="after")
    def _ids(self) -> "ChargerTariffs":
        for item in self.tariff_ids:
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,36}", item):
                raise ValueError(f"{item!r} is not an OCPI tariff id")
        if len(set(self.tariff_ids)) != len(self.tariff_ids):
            raise ValueError("tariff_ids lists a tariff twice")
        return self


class PlanSource(_Model):
    url: SafeUrl
    quote: str = Field(min_length=1, description="Copied word for word from the page.")
    checked: dt.date


# A price: pounds (£1.20), pence (48p, 48.5p) or a figure per kWh (0.48/kWh).
PRICE_IN_TEXT = re.compile(r"£|\d\s*p\b|\d\s*pence|\d\s*(?:/|per)\s*kwh", re.IGNORECASE)


class CheckedPage(_Model):
    """The provider's page a cheaper_direct entry rests on. Nothing is quoted from it
    (owner's decision, 15 November 2026): what it said is given in this project's words."""

    url: SafeUrl
    said: NeutralText = Field(
        description="What the page said, in this project's own words, never quoted and "
        "with no figures."
    )
    checked: dt.date


class CheaperDirect(_Model):
    """A way of paying an operator directly that its own pages show is cheaper than paying
    at the charger, said in this project's words without the price (ADR 0034). Only for an
    operator whose terms keep its prices off the map; where they allow reuse, its plans
    are listed instead."""

    pay_by: NeutralText = Field(
        min_length=1,
        description="How, in words that follow 'Cheaper', for example 'in the evyve app' or "
        "'with an IONITY subscription'.",
    )
    cheaper_than: NeutralText = Field(
        min_length=1,
        description="What it is cheaper than, in words that follow 'than', for example "
        "'paying by contactless'.",
    )
    needs_subscription: bool = Field(
        description="True when it needs a paid subscription or membership; False when the "
        "provider says none is needed."
    )
    conditions: NeutralText | None = Field(
        default=None,
        description="When or where it is cheapest, in one short sentence with no price, for "
        "example 'Lowest at weekends and on bank holidays.'",
    )
    only_where_dc: bool = Field(
        default=False,
        description="True to say it only at locations with a DC charger, for an operator "
        "whose AC chargers can only be paid for in its app, so they have no price at the "
        "charger to compare with.",
    )
    feed_check: NeutralText = Field(
        min_length=1,
        description="How the price in the operator's open data feed compares with the "
        "page's price at the charger, and on what date, without figures from the page: "
        "the note is only right where the map shows the price at the charger.",
    )
    source: CheckedPage

    @model_validator(mode="after")
    def _check(self) -> "CheaperDirect":
        texts = (self.pay_by, self.cheaper_than, self.conditions or "", self.source.said)
        for text in texts:
            if PRICE_IN_TEXT.search(text):
                raise ValueError(
                    f"cheaper_direct gives no price: remove the figure from {text!r} (ADR 0034)"
                )
        return self


class Plan(_Model):
    id: PlanId
    name: str = Field(min_length=1, description="The plan's name as the provider writes it.")
    pay_by: str = Field(
        min_length=1,
        description="How the driver pays, in plain words, for example 'Electroverse app or "
        "Electrocard'.",
    )
    monthly_fee: Money | None = Field(
        default=None,
        description="Pounds per month including VAT; 0 for no fee; null when not published.",
    )
    fee_note: NeutralText | None = Field(
        default=None, description="Minimum term, annual option, trial and so on."
    )
    price_per_kwh: Money | None = Field(
        default=None, description="Pounds per kWh including VAT, when a fixed price is published."
    )
    discount_percent: Annotated[Decimal, Field(gt=0, lt=100)] | None = Field(
        default=None, description="Percentage off, when the plan is published as a discount."
    )
    discount_of: NeutralText | None = Field(
        default=None,
        description="What the discount is taken off, in plain words, for example "
        '"Electroverse\'s own price on the IONITY network".',
    )
    includes_vat: bool | None = Field(
        description="Whether the provider says its prices include VAT; null when not stated, "
        "unless the owner has decided from other evidence, which conditions and the file's "
        "notes then say."
    )
    networks: list[str] = Field(
        min_length=1, description="Networks the plan applies to, as the provider names them."
    )
    operator_ids: list[str] = Field(
        default_factory=list,
        description="Ids from operators/ for those networks, so the map can show the plan "
        "at their locations. Only networks this project has a registry file for.",
    )
    conditions: NeutralText | None = Field(
        default=None, description="Times of day, charger speeds, caps or other fees."
    )
    only_at_some_times: bool = Field(
        default=False,
        description="True when the plan's price applies only at some times of day or on some "
        "days, as conditions says, so the map's label for it says 'from' (ADR 0026).",
    )
    only_at_some_chargers: bool = Field(
        default=False,
        description="True when the plan's price applies only to some of a network's chargers "
        "(rapid or fast ones, for example), as conditions says. Unless charger_tariffs names "
        "those chargers' tariffs, the map cannot tell which chargers it covers, so the price "
        "is shown in site details but never used for a map label or as the cheapest price at "
        "a site (ADR 0016).",
    )
    charger_tariffs: ChargerTariffs | None = Field(
        default=None,
        description="For a plan only_at_some_chargers with a fixed price per kWh: the "
        "tariffs, in the networks' own feeds, that the chargers it is for list. The map then "
        "uses its price at connectors that list one of them, and nowhere else (ADR 0016, "
        "amended 28 November 2026). Null when the feed does not tell those chargers apart.",
    )
    needs_testing: NeutralText | None = Field(
        default=None,
        description="Set when the provider's own pages disagree or something is unclear.",
    )
    source: PlanSource

    @model_validator(mode="after")
    def _check(self) -> "Plan":
        if (
            self.monthly_fee is None
            and self.price_per_kwh is None
            and self.discount_percent is None
        ):
            raise ValueError("a plan needs a published fee, price or discount")
        if self.price_per_kwh is not None and self.discount_percent is not None:
            raise ValueError("give a fixed price or a discount, not both")
        if self.discount_percent is not None and not self.discount_of:
            raise ValueError("a discount needs discount_of: what it is taken off")
        if self.discount_percent is None and self.discount_of:
            raise ValueError("discount_of is only for discounts")
        if self.charger_tariffs is not None and not self.only_at_some_chargers:
            raise ValueError("charger_tariffs is only for a plan only_at_some_chargers")
        if self.charger_tariffs is not None and self.price_per_kwh is None:
            raise ValueError("charger_tariffs is only for a plan with a fixed price per kWh")
        return self


class ProviderFile(_Model):
    id: ProviderId
    name: str = Field(min_length=1)
    kind: ProviderKind
    website: SafeUrl
    terms: ProviderTerms
    own_networks: list[str] = Field(
        default_factory=list,
        description="For an operator's own app and subscriptions: ids from operators/ for the "
        "networks it runs. Where its terms do not allow its plans to be listed, the details "
        "of these networks' locations say that its plans cannot be shown here (ADR 0016).",
    )
    plans: list[Plan] = Field(default_factory=list)
    cheaper_direct: list[CheaperDirect] = Field(
        default_factory=list,
        description="Ways of paying this operator directly that its own pages show are "
        "cheaper than paying at the charger, said without the price at its own networks' "
        "locations, because its terms keep the prices off the map (ADR 0034).",
    )
    notes: NeutralText | None = None

    @model_validator(mode="after")
    def _check(self) -> "ProviderFile":
        if self.plans and self.terms.reuse not in REUSABLE:
            raise ValueError(
                f"terms.reuse is {self.terms.reuse!r}: plans may only be listed when the "
                "provider's terms allow reuse"
            )
        if self.own_networks and self.kind != "operator":
            raise ValueError("own_networks is only for an operator's own provider file")
        if len(self.own_networks) != len(set(self.own_networks)):
            raise ValueError("own_networks must not repeat an id")
        if self.cheaper_direct and not self.own_networks:
            raise ValueError("cheaper_direct needs own_networks: the networks it applies to")
        if self.cheaper_direct and self.terms.reuse not in ("forbidden", "personal_use_only"):
            raise ValueError(
                "cheaper_direct is only for a provider whose terms keep its prices off the "
                "map; where reuse is allowed, list its plans with their prices instead"
            )
        ids = [p.id for p in self.plans]
        if len(ids) != len(set(ids)):
            raise ValueError("plan ids must be unique within a provider")
        site = _host(self.website)
        for plan in self.plans:
            if not _on_site(plan.source.url, site):
                raise ValueError(
                    f"plan {plan.id!r}: its source must be on the provider's own site ({site})"
                )
        for entry in self.cheaper_direct:
            if not _on_site(entry.source.url, site):
                raise ValueError(
                    f"cheaper_direct {entry.pay_by!r}: its source must be on the provider's "
                    f"own site ({site})"
                )
        return self


def _on_site(url: str, site: str) -> bool:
    return _host(url) == site or _host(url).endswith("." + site)


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.")

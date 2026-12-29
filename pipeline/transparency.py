"""Build the transparency page: where the data comes from, how it is fetched, what limits
apply, and what has been found.

    uv run python -m pipeline.transparency            # write the page and its JSON
    uv run python -m pipeline.transparency --check    # fail if the committed files are stale

The page is built only from the operator registry (operators/*.yaml), so it is the same
on every build. It has no scripts, no cookies and no third-party files. Wording comes from
the registry, where it is checked for neutral language, or from this module. The results
of each run are on the feed health page (pipeline/status.py).
"""

import argparse
import html
import json
import math
import sys
from datetime import UTC, date
from pathlib import Path

from adapters.http import SHARED_HOST_SECONDS
from adapters.sent_copy import CHANNEL_WORDS
from pipeline import seo
from pipeline.access import PHRASES
from pipeline.project import REPOSITORY_URL
from pipeline.registry import ROOT, RegistryError, load_registry
from schema.operator import (
    CHANNELS,
    ENGAGEMENT_ACTIONS,
    ENGAGEMENT_LABELS,
    LIMIT_MARGIN_SECONDS,
    MIN_SECONDS_BETWEEN_REQUESTS,
    DocumentedLimit,
    Engagement,
    OperatorConfig,
)

PAGE_PATH = ROOT / "site" / "transparency" / "index.html"
JSON_PATH = ROOT / "site" / "data" / "transparency.json"
DISCLAIMER_PATH = ROOT / "DISCLAIMER.md"

REGULATION = {
    "summary": (
        "The Public Charge Point Regulations 2023 set no limit on how often data users may "
        "request the data. Regulation 10(5) requires the data to be available free of charge "
        "without terms on its use. DfT's guidance allows terms covering the means of access, "
        "which is where operators' rate limits come from."
    ),
    "quotes": [
        {
            "text": (
                "terms and conditions covering the means of access to the data and API(s) "
                "are permissible"
            ),
            "source": "DfT, Public Charge Point Regulations 2023 guidance",
            "url": (
                "https://www.gov.uk/government/publications/the-public-charge-point-"
                "regulations-2023-guidance/public-charge-point-regulations-2023-guidance"
            ),
        },
    ],
}

# Prices whose feed gives no VAT rate (pipeline/pricing.py, ADR 0003 amended 22 October 2026).
VAT_RULE = {
    "decided": "2026-10-22",
    "summary": (
        "OCPI 2.2.1 prices exclude VAT, and each price can give the VAT rate that applies to "
        "it. Where every price in a tariff gives a rate, this project adds it and shows the "
        "price including VAT. A price with no rate is read by OCPI as having no VAT, but VAT "
        "on public charging in the UK is at the standard rate of 20%, so such a price is "
        "likely to be lower than what a driver pays."
    ),
    "observed": (
        "In the daily run of 22 October 2026, 10 of the 12 operators fetched gave a VAT rate "
        "on their prices, and char.gy and Clenergy EV gave none. char.gy's own pricing page "
        "gives each of its prices 20% higher than its feed does. Clenergy EV's website gives "
        "no charging prices, but 120 of the 126 prices per kWh in its feed come to a whole "
        "penny once 20% is added. The details are in each operator's findings above."
    ),
    "decision": (
        "The repository owner decided on 22 October 2026 that prices on the map should all "
        "include VAT, so they can be compared. For each operator listed here, VAT at the "
        "rate shown is added to every price that gives no rate, and the price says this "
        "project added it. A price with no rate from any other operator is shown as "
        'published and marked "VAT not stated". The tariffs themselves are published '
        "unchanged."
    ),
    "unstated_in_price": (
        "A feed can give no VAT rate on prices that its operator shows drivers as they are: "
        "Qwello's own public map shows the same prices as its feed. Adding VAT would then "
        "show a price higher than the operator charges. On 2 December 2026 the repository "
        "owner decided that for each operator listed here, prices that give no VAT rate are "
        "read as already including VAT: each is shown as published, to the tenth of a "
        "penny, including VAT, and says so. This is checked against the operator's own "
        "pages, not stated in its feed."
    ),
    "in_price": (
        "A feed can state a VAT rate on prices that seem to include VAT already: "
        "BrightGreen's display price equals the price with no VAT added, and some feeds "
        "give every price in whole pence as published, which adding the rate would not. "
        "Adding the rate would then show a price higher than the operator seems to charge. "
        "On 23 and 29 October 2026 the repository owner decided that for each operator "
        "listed here, the VAT its feed states is read as already in its prices: each price "
        "is shown as published, including VAT, and says so. This is inferred from the "
        "figures, not stated by the operators."
    ),
}

# Chargers hidden unless a visitor asks to see them (pipeline/access.py, ADR 0023).
PRIVATE_RULE = {
    "decided": "2026-10-11",
    "summary": (
        "The repository owner decided on 11 October 2026 that chargers marked as not for "
        'public use are hidden on the map unless a visitor ticks "Show chargers marked '
        'private or restricted" in the filters. OCPI 2.2.1 has no field that says a '
        "location is private, and no feed read so far marks one in any other field, so a "
        "location is marked only when the operator's own name for it contains one of these "
        "phrases, as whole words in any mix of capitals:"
    ),
    "phrases": [description for description, _ in PHRASES],
    "taxis": (
        "Separately, where the owner has decided so for an operator (see Sources above), a "
        "location where the operator marks every charger for taxis only is hidden in "
        'the same way, and each such charger is labelled "Taxis only".'
    ),
    "not_counted": (
        'Words that often name a place rather than a rule, such as "Fleet" in Fleetwood '
        'Road, "Depot", "Residential", "Visitor Centre" or "Blue Badge holders '
        'only", are not counted. A marked location is published unchanged: its details '
        "say which words were found, and the feed health page lists every location marked "
        "in the latest run."
    ),
}

FINDING_KINDS = {
    "spec_conformance": "Differs from OCPI 2.2.1",
    "data_quality": "Data quirk",
    "access": "Access",
    "documentation": "Documentation",
}
# Footer links on every page. All stay on the site except "Source code" (the owner's
# request, 11 October 2026); pipeline/documents.py publishes the documents as pages.
LINKS = (
    ("Prices by network", "../networks/"),
    ("UK charging in numbers", "../uk-charging-in-numbers/"),
    ("This map in numbers", "../map-in-numbers/"),
    ("Disclaimer", "../disclaimer/"),
    ("Data sources and licences", "../data-licences/"),
    ("Get the data", "../get-the-data/"),
    ("Privacy and cookies", "../privacy/"),
    ("Security policy", "../security/"),
    ("Transparency", "../transparency/"),
    ("Feed health", "../status/"),
    ("Findings", "../findings/"),
    ("Report a mistake", "../report/"),
    ("Source code", REPOSITORY_URL),
)
# What search results and shared links say about this page (pipeline/seo.py).
DESCRIPTION = (
    "Every source of UK charge point data this map uses or plans to use: how each operator "
    "publishes it, its licence, rate limits, access requests and findings."
)


def short_disclaimer(path: Path = DISCLAIMER_PATH) -> str:
    """The quoted short version under "## Short version" in DISCLAIMER.md."""
    lines, inside = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            inside = line.strip() == "## Short version"
        elif inside and line.startswith(">"):
            lines.append(line.lstrip("> ").strip())
    if not lines:
        raise ValueError(f"no short version found in {path}")
    return " ".join(lines)


def human_seconds(seconds: float) -> str:
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute"), (1, "second")):
        if seconds >= size and seconds % size == 0:
            count = int(seconds // size)
            return f"{count} {unit}" if count == 1 else f"{count} {unit}s"
    return f"{seconds:g} seconds"


def describe_limit(limit: DocumentedLimit) -> str:
    where = "all requests" if limit.endpoint == "all" else f"the {limit.endpoint} endpoint"
    if limit.scope:
        where += f" ({limit.scope})"
    return f"{limit.requests} per {human_seconds(limit.per_seconds)} for {where}"


def max_per_hour(gap: float) -> int:
    """Most requests that can start within any one hour when each is gap seconds apart."""
    return math.ceil(3600 / gap - 1e-9)


def rate_limit_view(config: OperatorConfig) -> dict:
    """Our setting next to the operator's published limits, and how they compare."""
    rate = config.rate_limit
    gap = rate.min_seconds_between_requests
    per_hour = max_per_hour(gap)
    ours = (
        f"At least {gap:g} s between requests to the operator's host, measured from the end "
        f"of the previous request (at most {per_hour} in any hour), retries included."
    )
    per_key = config.limits_per_key
    if per_key is not None:
        ours = (
            f"At least {gap:g} s between requests with the operator's own key, measured from "
            f"the end of the previous request (at most {per_hour} in any hour with it), "
            f"retries included. The limits are read as applying to each key, by the owner's "
            f"decision of {per_key.decided}; requests to the host are still sent one at a "
            f"time, at least {SHARED_HOST_SECONDS:g} s apart."
        )
    allowance = config.limits_as_allowance
    if per_key is not None and allowance is not None:
        ours = (
            f"Each published limit is kept as an allowance for the operator's own key, by "
            f"the owner's decisions of {per_key.decided} (limits per key) and "
            f"{allowance.decided} (an allowance): no period of a limit's length plus "
            f"{LIMIT_MARGIN_SECONDS:g} s holds more than one request fewer than it allows, "
            f"retries included, and each request with the key starts at least "
            f"{SHARED_HOST_SECONDS:g} s after its last one finished. At most "
            f"{allowance.at_once} requests go to the host at the same time, started at least "
            f"{MIN_SECONDS_BETWEEN_REQUESTS:g} s apart. Any retry, wait the server asks for "
            f"or refusal brings back {gap:g} s between requests with each key (at most "
            f"{per_hour} in any hour with it), one request at a time at the host, for the "
            "rest of the run."
        )
    if rate.limits:
        needed = max(limit.min_interval for limit in rate.limits)
        comparison = (
            f"Within every published limit. The strictest needs {needed:g} s between "
            f"requests; this project waits {gap:g} s, which includes a safety margin."
        )
        if allowance is not None:
            comparison = (
                "Within every published limit, keeping one request in hand in each limit's "
                f"period as a safety margin; after any sign of trouble, {gap:g} s between "
                "requests, which includes a safety margin."
            )
        difference = (
            "The operator sets a limit; the regulations set none. DfT guidance allows such "
            "terms on access."
        )
    elif rate.limits_checked != "unknown":
        comparison = (
            f"No limit published (checked {rate.limits_checked}). The gap is our own choice."
        )
        difference = "Neither the operator nor the regulations set a limit."
    else:
        comparison = "The operator's pages have not been checked for limits yet."
        difference = "Not known yet."
    return {
        "our_gap_seconds": gap,
        "our_max_per_hour": per_hour,
        "ours": ours,
        "published": [
            {
                "text": describe_limit(limit),
                "publisher": limit.publisher,
                "quote": limit.quote,
                "source_url": limit.source_url,
                "checked": str(limit.checked),
            }
            for limit in rate.limits
        ],
        "limits_checked": str(rate.limits_checked),
        "comparison": comparison,
        "difference_from_regulations": difference,
        "notes": rate.notes,
        "per_key": (
            {
                "decided": str(per_key.decided),
                "basis": per_key.basis,
                "evidence_url": per_key.evidence_url,
            }
            if per_key
            else None
        ),
        "allowance": (
            {
                "decided": str(allowance.decided),
                "basis": allowance.basis,
                "at_once": allowance.at_once,
                "at_once_source": allowance.at_once_source,
                "evidence_url": allowance.evidence_url,
            }
            if per_key and allowance
            else None
        ),
    }


def engagement_headline(engagement: Engagement) -> str:
    """The status label with the date it was last confirmed. Only dates, never day counts."""
    label = ENGAGEMENT_LABELS[engagement.status]
    if engagement.as_of is None:
        return f"{label} (no dated check yet)"
    return f"{label} (as of {engagement.as_of})"


def last_response_text(engagement: Engagement) -> str:
    """For example "2026-10-05 (Reply received)", or what to show when there is none."""
    response = engagement.last_response()
    if response is not None:
        return f"{response.date} ({ENGAGEMENT_ACTIONS[response.action]})"
    return "None recorded" if engagement.last_sent() is not None else "No request sent"


def engagement_view(engagement: Engagement) -> dict:
    sent = engagement.last_sent()
    response = engagement.last_response()
    return {
        "status": engagement.status,
        "label": ENGAGEMENT_LABELS[engagement.status],
        "headline": engagement_headline(engagement),
        "as_of": str(engagement.as_of) if engagement.as_of else None,
        "last_request": str(sent.date) if sent else None,
        "last_response": (
            {"date": str(response.date), "action": response.action} if response else None
        ),
        "last_response_text": last_response_text(engagement),
        "evidence": [
            {"date": str(e.date), "url": e.url, "file": e.file, "note": e.note}
            for e in engagement.evidence
        ],
        "log": [
            {
                "date": str(e.date),
                "action": e.action,
                "action_label": ENGAGEMENT_ACTIONS[e.action],
                "channel": e.channel,
                "channel_label": CHANNELS[e.channel] if e.channel else None,
                "summary": e.summary,
                "quote": e.quote,
                "evidence_url": e.evidence_url,
                "evidence_file": e.evidence_file,
            }
            for e in engagement.log
        ],
    }


def operator_view(config: OperatorConfig) -> dict:
    feeds = [
        {"kind": kind, "url": endpoint.url, "status": endpoint.status}
        for kind, endpoint in config.endpoints.items()
    ]
    feeds += [
        {"kind": kind, "url": endpoint.url, "status": endpoint.status}
        for pair in config.more_endpoints
        for kind, endpoint in (("locations", pair.locations), ("tariffs", pair.tariffs))
    ]
    if not feeds and config.base_url != "unknown":
        feeds = [{"kind": "base", "url": config.base_url, "status": "documented"}]
    return {
        "id": config.id,
        "name": config.display_name,
        "enabled": config.enabled,
        "adapter": config.adapter,
        "engagement": engagement_view(config.engagement),
        "access_requested": str(config.access_requested) if config.access_requested else None,
        "access_granted": str(config.access_granted) if config.access_granted else None,
        "feeds": feeds,
        "licence": (
            {
                "name": config.licence.name,
                "url": config.licence.url,
                "checked": str(config.licence.checked),
            }
            if config.licence
            else None
        ),
        "attribution": config.attribution,
        "missing_publish_flag": (
            {
                "decided": str(config.missing_publish_flag.decided),
                "basis": config.missing_publish_flag.basis,
                "evidence_url": config.missing_publish_flag.evidence_url,
            }
            if config.missing_publish_flag
            else None
        ),
        "swapped_coordinates": (
            {
                "decided": str(config.swapped_coordinates.decided),
                "basis": config.swapped_coordinates.basis,
                "sign_missing": [
                    {"id": n.id, "name": n.name, "postal_code": n.postal_code}
                    for n in config.swapped_coordinates.sign_missing
                ],
            }
            if config.swapped_coordinates
            else None
        ),
        "line_to_line_voltage": (
            {
                "decided": str(config.line_to_line_voltage.decided),
                "basis": config.line_to_line_voltage.basis,
                "evidence_url": config.line_to_line_voltage.evidence_url,
                "published_volts": config.line_to_line_voltage.published_volts,
                "read_as_volts": config.line_to_line_voltage.read_as_volts,
            }
            if config.line_to_line_voltage
            else None
        ),
        "assumed_ac_phases": (
            {
                "decided": str(config.assumed_ac_phases.decided),
                "basis": config.assumed_ac_phases.basis,
                "evidence_url": config.assumed_ac_phases.evidence_url,
                "power_type": config.assumed_ac_phases.power_type,
            }
            if config.assumed_ac_phases
            else None
        ),
        "nonstandard_statuses": (
            {
                "decided": str(config.nonstandard_statuses.decided),
                "basis": config.nonstandard_statuses.basis,
                "evidence_url": config.nonstandard_statuses.evidence_url,
                "statuses": dict(config.nonstandard_statuses.statuses),
            }
            if config.nonstandard_statuses
            else None
        ),
        "tariffs_from": (
            {
                "decided": str(config.tariffs_from.decided),
                "basis": config.tariffs_from.basis,
                "evidence_url": config.tariffs_from.evidence_url,
                "operators": list(config.tariffs_from.operators),
            }
            if config.tariffs_from
            else None
        ),
        "nonstandard_parking_restrictions": (
            {
                "decided": str(config.nonstandard_parking_restrictions.decided),
                "basis": config.nonstandard_parking_restrictions.basis,
                "evidence_url": config.nonstandard_parking_restrictions.evidence_url,
                "restrictions": dict(config.nonstandard_parking_restrictions.restrictions),
            }
            if config.nonstandard_parking_restrictions
            else None
        ),
        "zero_price_tariffs": (
            {
                "decided": str(config.zero_price_tariffs.decided),
                "basis": config.zero_price_tariffs.basis,
                "evidence_url": config.zero_price_tariffs.evidence_url,
                "tariffs": len(config.zero_price_tariffs.tariff_ids),
            }
            if config.zero_price_tariffs
            else None
        ),
        "untimed_price_elements": (
            {
                "decided": str(config.untimed_price_elements.decided),
                "basis": config.untimed_price_elements.basis,
                "evidence_url": config.untimed_price_elements.evidence_url,
            }
            if config.untimed_price_elements
            else None
        ),
        "narrower_elements_first": (
            {
                "decided": str(config.narrower_elements_first.decided),
                "basis": config.narrower_elements_first.basis,
                "evidence_url": config.narrower_elements_first.evidence_url,
            }
            if config.narrower_elements_first
            else None
        ),
        "vat_not_stated": (
            {
                "decided": str(config.vat_not_stated.decided),
                "basis": config.vat_not_stated.basis,
                "evidence_url": config.vat_not_stated.evidence_url,
                "add_percent": config.vat_not_stated.add_percent,
            }
            if config.vat_not_stated
            else None
        ),
        "vat_in_price": (
            {
                "decided": str(config.vat_in_price.decided),
                "basis": config.vat_in_price.basis,
                "evidence_url": config.vat_in_price.evidence_url,
            }
            if config.vat_in_price
            else None
        ),
        "vat_unstated_in_price": (
            {
                "decided": str(config.vat_unstated_in_price.decided),
                "basis": config.vat_unstated_in_price.basis,
                "evidence_url": config.vat_unstated_in_price.evidence_url,
            }
            if config.vat_unstated_in_price
            else None
        ),
        "socket_types": (
            {
                "decided": str(config.socket_types.decided),
                "basis": config.socket_types.basis,
                "evidence_url": config.socket_types.evidence_url,
                "types": dict(config.socket_types.types),
            }
            if config.socket_types
            else None
        ),
        "status_from_connectors": (
            {
                "decided": str(config.status_from_connectors.decided),
                "basis": config.status_from_connectors.basis,
                "evidence_url": config.status_from_connectors.evidence_url,
            }
            if config.status_from_connectors
            else None
        ),
        "floor_level_not_read": (
            {
                "decided": str(config.floor_level_not_read.decided),
                "basis": config.floor_level_not_read.basis,
                "evidence_url": config.floor_level_not_read.evidence_url,
            }
            if config.floor_level_not_read
            else None
        ),
        "own_feed_over_copies": (
            {
                "decided": str(config.own_feed_over_copies.decided),
                "basis": config.own_feed_over_copies.basis,
                "evidence_url": config.own_feed_over_copies.evidence_url,
                "operators": list(config.own_feed_over_copies.operators),
                "codes": " ".join(
                    config.own_feed_over_copies.copies_codes(
                        config.ocpi_country_code, config.ocpi_party_id
                    )
                ),
                "own_codes": config.own_feed_over_copies.copies_party_id is None,
            }
            if config.own_feed_over_copies
            else None
        ),
        "covered_by": (
            {
                "decided": str(config.covered_by.decided),
                "basis": config.covered_by.basis,
                "evidence_url": config.covered_by.evidence_url,
                "operators": list(config.covered_by.operators),
            }
            if config.covered_by
            else None
        ),
        "own_sites_over_old_records": (
            {
                "decided": str(config.own_sites_over_old_records.decided),
                "basis": config.own_sites_over_old_records.basis,
                "evidence_url": config.own_sites_over_old_records.evidence_url,
                "operator": config.own_sites_over_old_records.operator,
                "checked": str(config.own_sites_over_old_records.checked),
                "locations": len(config.own_sites_over_old_records.locations),
            }
            if config.own_sites_over_old_records
            else None
        ),
        "relay": (
            {
                "decided": str(config.relay.decided),
                "reason": config.relay.reason,
                "evidence_url": config.relay.evidence_url,
            }
            if config.relay
            else None
        ),
        "expired_certificate": (
            {
                "decided": str(config.expired_certificate.decided),
                "basis": config.expired_certificate.basis,
                "evidence_url": config.expired_certificate.evidence_url,
                "host": config.expired_certificate.host,
                "sha256": config.expired_certificate.sha256,
                "expired": str(config.expired_certificate.expired),
            }
            if config.expired_certificate
            else None
        ),
        "excluded_locations": (
            {
                "decided": str(config.excluded_locations.decided),
                "basis": config.excluded_locations.basis,
                "evidence_url": config.excluded_locations.evidence_url,
                "locations": [
                    {"id": location.id, "name": location.name, "evse_uids": location.evse_uids}
                    for location in config.excluded_locations.locations
                ],
            }
            if config.excluded_locations
            else None
        ),
        "sent_copy": (
            {
                "decided": str(config.sent_copy.decided),
                "basis": config.sent_copy.basis,
                "evidence_file": config.sent_copy.evidence_file,
                "channel": config.sent_copy.channel,
                "received": str(config.sent_copy.received),
                "made_at": config.sent_copy.made_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"),
                "files": [config.sent_copy.locations, config.sent_copy.tariffs],
            }
            if config.sent_copy
            else None
        ),
        "rate_limit": rate_limit_view(config),
        "findings": [
            {
                "date": str(f.date),
                "kind": f.kind,
                "kind_label": FINDING_KINDS[f.kind],
                "summary": f.summary,
                "handling": f.handling,
                "evidence_url": f.evidence_url,
                "status": f.status,
                "resolved_date": str(f.resolved_date) if f.resolved_date else None,
            }
            for f in config.findings
        ],
    }


def last_reviewed(operators: dict[str, OperatorConfig]) -> str:
    """The latest date recorded anywhere in the registry, so the page is reproducible."""
    dates: list[date] = []
    for config in operators.values():
        candidates = [
            config.rate_limit.limits_checked,
            config.licence.checked if config.licence else "unknown",
            *(e.date for e in config.engagement.evidence),
            *(e.date for e in config.engagement.log),
            *(f.date for f in config.findings),
            *(f.resolved_date for f in config.findings),
            *(limit.checked for limit in config.rate_limit.limits),
            config.access_requested,
            config.access_granted,
            config.missing_publish_flag.decided if config.missing_publish_flag else None,
            config.relay.decided if config.relay else None,
            config.swapped_coordinates.decided if config.swapped_coordinates else None,
            config.nonstandard_statuses.decided if config.nonstandard_statuses else None,
            config.line_to_line_voltage.decided if config.line_to_line_voltage else None,
            config.assumed_ac_phases.decided if config.assumed_ac_phases else None,
            (
                config.nonstandard_parking_restrictions.decided
                if config.nonstandard_parking_restrictions
                else None
            ),
            config.tariffs_from.decided if config.tariffs_from else None,
            config.zero_price_tariffs.decided if config.zero_price_tariffs else None,
            config.untimed_price_elements.decided if config.untimed_price_elements else None,
            config.narrower_elements_first.decided if config.narrower_elements_first else None,
            config.vat_not_stated.decided if config.vat_not_stated else None,
            config.vat_in_price.decided if config.vat_in_price else None,
            config.vat_unstated_in_price.decided if config.vat_unstated_in_price else None,
            config.socket_types.decided if config.socket_types else None,
            config.status_from_connectors.decided if config.status_from_connectors else None,
            config.floor_level_not_read.decided if config.floor_level_not_read else None,
            config.own_feed_over_copies.decided if config.own_feed_over_copies else None,
            config.covered_by.decided if config.covered_by else None,
            (
                config.own_sites_over_old_records.decided
                if config.own_sites_over_old_records
                else None
            ),
            config.expired_certificate.decided if config.expired_certificate else None,
            config.excluded_locations.decided if config.excluded_locations else None,
            config.sent_copy.decided if config.sent_copy else None,
            config.sent_copy.received if config.sent_copy else None,
        ]
        dates += [d for d in candidates if isinstance(d, date)]
    return max(dates).isoformat() if dates else "unknown"


def build(operators: dict[str, OperatorConfig]) -> dict:
    ordered = sorted(operators.values(), key=lambda c: (not c.enabled, c.display_name.lower()))
    return {
        "last_reviewed": last_reviewed(operators),
        "disclaimer": short_disclaimer(),
        "regulation": REGULATION,
        "vat_rule": VAT_RULE,
        "private_rule": PRIVATE_RULE,
        "operators": [operator_view(c) for c in ordered],
    }


# HTML


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _link(url: str | None, text: str) -> str:
    return f'<a href="{_e(url)}">{_e(text)}</a>' if url else _e(text)


def _feed_url(url: str) -> str:
    """A link, unless the URL is a template such as .../tariffs/{tariffId}."""
    return f"<code>{_e(url)}</code>" if "{" in url else _link(url, url)


def _sources_table(data: dict) -> str:
    rows = []
    names_by_id = {op["id"]: op["name"] for op in data["operators"]}
    for op in data["operators"]:
        feeds = (
            "<br>".join(
                f"{_e(f['kind'])}: {_feed_url(f['url'])}"
                + ("" if f["status"] == "documented" else " (needs testing)")
                for f in op["feeds"]
            )
            or "None known"
        )
        licence = op["licence"]
        licence_text = (
            f"{_link(licence['url'], licence['name'])}, terms checked {_e(licence['checked'])}"
            if licence
            else "Not checked yet"
        )
        decision = op["missing_publish_flag"]
        no_flag = (
            f"Shown: {_e(decision['basis'])} (decided {_e(decision['decided'])}, "
            f"{_link(decision['evidence_url'], 'evidence')})"
            if decision
            else "Not shown"
        )
        evidence = (
            "<br>".join(
                _link(e["url"], "date not recorded" if e["date"] == "unknown" else e["date"])
                + (f": {_e(e['note'])}" if e["note"] else "")
                for e in op["engagement"]["evidence"]
            )
            or "None yet"
        )
        relay = op["relay"]
        fetched = "Yes" if op["enabled"] else "No"
        copy = op["sent_copy"]
        if op["enabled"] and copy:
            files = ", ".join(
                _link(f"{REPOSITORY_URL}/blob/main/{file}", file) for file in copy["files"]
            )
            message = _evidence_link(None, copy["evidence_file"])
            fetched = (
                "No requests are made. The map shows a copy the operator sent"
                f"{CHANNEL_WORDS[copy['channel']]} on {_e(copy['received'])}, made "
                f"{_e(copy['made_at'])}, read as sent on every run, with every charger "
                f"status shown as unknown, by the owner's decision of {_e(copy['decided'])}: "
                f"{_e(copy['basis'])} ({message} of the message; files: {files})"
            )
        covered = op["covered_by"]
        if not op["enabled"] and covered:
            feeds = [_e(names_by_id.get(i, i)) for i in covered["operators"]]
            if len(feeds) == 1:
                through, whose = f"{feeds[0]}&rsquo;s feed", "that feed&rsquo;s"
            else:
                through, whose = f"the feeds of {', '.join(feeds)}", "their"
            fetched = (
                f"No. Its sites reach the map through {through}, so the feed health page "
                f"shows it with {whose} colour, by the owner's decision of "
                f"{_e(covered['decided'])}: {_e(covered['basis'])} "
                f"({_link(covered['evidence_url'], 'evidence')})"
            )
        if op["enabled"] and relay:
            fetched += (
                f", through the project's relay since {_e(relay['decided'])}: "
                f"{_e(relay['reason'])} ({_link(relay['evidence_url'], 'evidence')})"
            )
        swapped = op["swapped_coordinates"]
        if op["enabled"] and swapped:
            fetched += (
                f". Coordinates that are obviously the wrong way round, or obviously missing "
                f"a minus sign, are corrected and marked on the map, by the owner's decision "
                f"of {_e(swapped['decided'])}: "
                f"{_e(swapped['basis'])}"
            )
            if swapped["sign_missing"]:
                named = ", ".join(
                    f"{_e(n['name'])} ({_e(n['postal_code'])}, id {_e(n['id'])})"
                    for n in swapped["sign_missing"]
                )
                fetched = fetched.rstrip(".")
                fetched += (
                    ". Named by the owner as missing a minus sign although the point as "
                    f"published is inside the UK: {named}"
                )
        voltage = op["line_to_line_voltage"]
        if op["enabled"] and voltage:
            fetched = fetched.rstrip(".")
            fetched += (
                f". AC connectors that give {voltage['published_volts']} V and no power "
                f"figure have their power worked out at {voltage['read_as_volts']} V, each "
                f"saying so, by the owner's decision of {_e(voltage['decided'])}: "
                f"{_e(voltage['basis'])} ({_link(voltage['evidence_url'], 'evidence')})"
            )
        assumed = op["assumed_ac_phases"]
        if op["enabled"] and assumed:
            phases = "single phase" if assumed["power_type"] == "ac_1_phase" else "three phase"
            fetched = fetched.rstrip(".")
            fetched += (
                f". AC connectors that give no number of phases are read as {phases}, with "
                f"their power worked out from the published voltage and current, each saying "
                f"so, by the owner's decision of {_e(assumed['decided'])}: "
                f"{_e(assumed['basis'])} ({_link(assumed['evidence_url'], 'evidence')})"
            )
        statuses = op["nonstandard_statuses"]
        if op["enabled"] and statuses:
            fetched = fetched.rstrip(".")  # a basis may end with its own full stop
            fetched += (
                f". Statuses that are not OCPI values are shown by the owner's decision of "
                f"{_e(statuses['decided'])}: {_e(statuses['basis'])} "
                f"({_link(statuses['evidence_url'], 'evidence')})"
            )
        related = op["tariffs_from"]
        if op["enabled"] and related:
            names = ", ".join(_e(names_by_id.get(i, i)) for i in related["operators"])
            fetched = fetched.rstrip(".")
            fetched += (
                f". Connectors that name a tariff only {names} publishes are priced from that "
                f"exact tariff, never by name, by the owner's decision of "
                f"{_e(related['decided'])}: {_e(related['basis'])} "
                f"({_link(related['evidence_url'], 'evidence')})"
            )
        parking = op["nonstandard_parking_restrictions"]
        if op["enabled"] and parking:
            fetched = fetched.rstrip(".")
            fetched += (
                f". Parking restrictions that are not OCPI values are read by the owner's "
                f"decision of {_e(parking['decided'])}: {_e(parking['basis'])} "
                f"({_link(parking['evidence_url'], 'evidence')})"
            )
        zero = op["zero_price_tariffs"]
        if op["enabled"] and zero:
            one = zero["tariffs"] == 1
            named = "1 tariff" if one else f"{zero['tariffs']} tariffs"
            fetched = fetched.rstrip(".")
            fetched += (
                f". {named} whose prices are all zero, named by exact id, "
                f"{'shows' if one else 'show'} "
                f"&quot;Price unknown&quot; rather than &quot;Free&quot;, by the owner's "
                f"decision of {_e(zero['decided'])}: {_e(zero['basis'])} "
                f"({_link(zero['evidence_url'], 'evidence')})"
            )
        untimed = op["untimed_price_elements"]
        if op["enabled"] and untimed:
            fetched = fetched.rstrip(".")
            fetched += (
                f". Tariffs that list different prices with no conditions show every one, "
                f"from the lowest to the highest, by the owner's decision of "
                f"{_e(untimed['decided'])}: {_e(untimed['basis'])} "
                f"({_link(untimed['evidence_url'], 'evidence')})"
            )
        narrower = op["narrower_elements_first"]
        if op["enabled"] and narrower:
            fetched = fetched.rstrip(".")
            fetched += (
                f". Where parts of a tariff can apply at the same time, the one that applies in "
                f"fewer cases is used, whatever order the feed lists them in, by the owner's "
                f"decision of {_e(narrower['decided'])}: {_e(narrower['basis'])} "
                f"({_link(narrower['evidence_url'], 'evidence')})"
            )
        vat = op["vat_not_stated"]
        if op["enabled"] and vat:
            fetched = fetched.rstrip(".")
            rate = f"{vat['add_percent']:g}%"
            fetched += (
                f". Prices that give no VAT rate have VAT at {_e(rate)} "
                f"added, by the owner's decision of {_e(vat['decided'])}: {_e(vat['basis'])} "
                f"({_link(vat['evidence_url'], 'evidence')})"
            )
        in_price = op["vat_in_price"]
        if op["enabled"] and in_price:
            fetched = fetched.rstrip(".")
            fetched += (
                ". The VAT each price states is read as already in the price, so it is not "
                f"added again, by the owner's decision of {_e(in_price['decided'])}: "
                f"{_e(in_price['basis'])} ({_link(in_price['evidence_url'], 'evidence')})"
            )
        unstated = op["vat_unstated_in_price"]
        if op["enabled"] and unstated:
            fetched = fetched.rstrip(".")
            fetched += (
                ". Prices that give no VAT rate are read as already including VAT and shown "
                f"as published, by the owner's decision of {_e(unstated['decided'])}: "
                f"{_e(unstated['basis'])} ({_link(unstated['evidence_url'], 'evidence')})"
            )
        sockets = op["socket_types"]
        if op["enabled"] and sockets:
            readings = ", ".join(
                f"&ldquo;{_e(value)}&rdquo; as {_e(standard)}"
                for value, standard in sockets["types"].items()
            )
            fetched = fetched.rstrip(".")
            fetched += (
                ". Where a connector gives no plug type (standard), its socket_type is read: "
                f"{readings}, by the owner's decision of {_e(sockets['decided'])}: "
                f"{_e(sockets['basis'])} ({_link(sockets['evidence_url'], 'evidence')})"
            )
        from_connectors = op["status_from_connectors"]
        if op["enabled"] and from_connectors:
            fetched = fetched.rstrip(".")
            fetched += (
                ". Where a charger's status is not an OCPI 2.2.1 value, it is taken from "
                "its connectors' status when they all give the same OCPI 2.2.1 status, and is "
                "unknown otherwise, by the owner's decision of "
                f"{_e(from_connectors['decided'])}: {_e(from_connectors['basis'])} "
                f"({_link(from_connectors['evidence_url'], 'evidence')})"
            )
        floor = op["floor_level_not_read"]
        if op["enabled"] and floor:
            fetched = fetched.rstrip(".")
            fetched += (
                ". No floor level is shown for its chargers, by the owner's decision of "
                f"{_e(floor['decided'])}: {_e(floor['basis'])} "
                f"({_link(floor['evidence_url'], 'evidence')})"
            )
        copies = op["own_feed_over_copies"]
        if op["enabled"] and copies:
            names = ", ".join(_e(names_by_id.get(i, i)) for i in copies["operators"])
            fetched = fetched.rstrip(".")
            fetched += (
                f". While its own locations are on the map, the locations {names} "
                f"{'sends' if len(copies['operators']) == 1 else 'send'} under "
                + (
                    "its country and party codes"
                    if copies["own_codes"]
                    else f"the country and party codes {_e(copies['codes'])}"
                )
                + " are left off and listed on the feed health page, by the "
                f"owner's decision of {_e(copies['decided'])}: {_e(copies['basis'])} "
                f"({_link(copies['evidence_url'], 'evidence')})"
            )
        older = op["own_sites_over_old_records"]
        if op["enabled"] and older:
            other = _e(names_by_id.get(older["operator"], older["operator"]))
            fetched = fetched.rstrip(".")
            fetched += (
                f". {older['locations']} older records of its locations in {other}&rsquo;s "
                "feed, each named by its id and paired with one of its own at the same place "
                f"(matched by coordinates and names on {_e(older['checked'])}), are left off "
                "while the location it is paired with is on the map, and listed on the feed "
                f"health page, by the owner's decision of {_e(older['decided'])}: "
                f"{_e(older['basis'])} ({_link(older['evidence_url'], 'evidence')})"
            )
        certificate = op["expired_certificate"]
        if op["enabled"] and certificate:
            fetched = fetched.rstrip(".")
            fetched += (
                f". Read past the TLS certificate of {_e(certificate['host'])}, which expired "
                f"on {_e(certificate['expired'])}, by the owner's decision of "
                f"{_e(certificate['decided'])}: {_e(certificate['basis'])} The certificate's "
                "chain and host name are still checked, and only that one certificate "
                f"(SHA-256 <code>{_e(certificate['sha256'])}</code>) or one in date is "
                f"accepted ({_link(certificate['evidence_url'], 'evidence')})"
            )
        excluded = op["excluded_locations"]
        if op["enabled"] and excluded:
            names = ", ".join(
                f"{_e(location['name'])} (id {_e(location['id'])}"
                + (
                    f", only EVSE {_e(', '.join(location['evse_uids']))})"
                    if location["evse_uids"]
                    else ")"
                )
                for location in excluded["locations"]
            )
            fetched = fetched.rstrip(".")
            fetched += (
                f". Left off the map by the owner's decision of {_e(excluded['decided'])}: "
                f"{names}. {_e(excluded['basis'])} "
                f"({_link(excluded['evidence_url'], 'evidence')})"
            )
        rows.append(
            "<tr>"
            f'<th scope="row">{_e(op["name"])}</th>'
            f"<td>{_e(op['engagement']['label'])}</td>"
            f"<td>{fetched}</td>"
            f"<td>{feeds}</td>"
            f"<td>{licence_text}</td>"
            f"<td>{no_flag}</td>"
            f"<td>{evidence}</td>"
            "</tr>"
        )
    return (
        "<table><caption>Sources and how each one publishes its data</caption>"
        '<thead><tr><th scope="col">Operator</th><th scope="col">How data is published</th>'
        '<th scope="col">Fetched by this project</th><th scope="col">Feeds</th>'
        '<th scope="col">Licence</th><th scope="col">Locations with no publish flag</th>'
        '<th scope="col">Evidence</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _evidence_link(url: str | None, file: str | None) -> str:
    if url:
        return _link(url, "evidence")
    if file:
        return _link(f"{REPOSITORY_URL}/blob/main/{file}", "saved copy")
    return ""


def _engagement_table(data: dict) -> str:
    rows = []
    for op in data["operators"]:
        engagement = op["engagement"]
        latest = engagement["log"][-1] if engagement["log"] else None
        step = (
            f"{_e(latest['date'])}: {_e(latest['action_label'])}. {_e(latest['summary'])}"
            if latest
            else "No log entry yet"
        )
        rows.append(
            "<tr>"
            f'<th scope="row">{_e(op["name"])}</th>'
            f"<td>{_e(engagement['headline'])}</td>"
            f"<td>{_e(op['access_requested'] or 'Not requested')}</td>"
            f"<td>{_e(engagement['last_request'] or 'None')}</td>"
            f"<td>{_e(engagement['last_response_text'])}</td>"
            f"<td>{_e(op['access_granted'] or 'None')}</td>"
            f"<td>{step}</td>"
            "</tr>"
        )
    return (
        "<table><caption>Access status for every known operator</caption>"
        '<thead><tr><th scope="col">Operator</th><th scope="col">Status</th>'
        '<th scope="col">First requested</th><th scope="col">Last request or follow-up</th>'
        '<th scope="col">Last response from the operator</th><th scope="col">Key issued</th>'
        '<th scope="col">Latest step</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _engagement_logs(data: dict) -> str:
    parts = []
    for op in data["operators"]:
        log = op["engagement"]["log"]
        if not log:
            continue
        rows = "".join(
            "<tr>"
            f"<td>{_e(e['date'])}</td>"
            f"<td>{_e(e['action_label'])}</td>"
            f"<td>{_e(e['channel_label'] or '')}</td>"
            f"<td>{_e(e['summary'])}</td>"
            f"<td>{'&ldquo;' + _e(e['quote']) + '&rdquo;' if e['quote'] else ''}</td>"
            f"<td>{_evidence_link(e['evidence_url'], e['evidence_file'])}</td>"
            "</tr>"
            for e in log
        )
        parts.append(
            f"<table><caption>{_e(op['name'])}</caption>"
            '<thead><tr><th scope="col">Date</th><th scope="col">Step</th>'
            '<th scope="col">Channel</th><th scope="col">What happened</th>'
            '<th scope="col">Operator&rsquo;s words</th><th scope="col">Evidence</th>'
            f"</tr></thead><tbody>{rows}</tbody></table>"
        )
    return "".join(parts) or "<p>Nothing recorded yet.</p>"


def _rate_table(data: dict) -> str:
    rows = []
    for op in data["operators"]:
        rate = op["rate_limit"]
        published = "<br>".join(
            f"{_e(p['text'])}, published by {_e(p['publisher'])}: "
            f"&ldquo;{_e(p['quote'])}&rdquo; "
            f"({_link(p['source_url'], 'source')}, checked {_e(p['checked'])})"
            for p in rate["published"]
        ) or (
            f"None published (checked {_e(rate['limits_checked'])})"
            if rate["limits_checked"] != "unknown"
            else "Not checked yet"
        )
        notes = f"<br>{_e(rate['notes'])}" if rate["notes"] else ""
        if rate["per_key"]:
            per_key = rate["per_key"]
            notes += (
                f"<br>Limits read per key by the owner's decision of {_e(per_key['decided'])}: "
                f"{_e(per_key['basis'])} ({_link(per_key['evidence_url'], 'evidence')})"
            )
        if rate["allowance"]:
            allowance = rate["allowance"]
            notes += (
                "<br>Limits read as an allowance, at most "
                f"{_e(str(allowance['at_once']))} requests at once, by the owner's decision of "
                f"{_e(allowance['decided'])}: {_e(allowance['basis'])} "
                f"{_e(allowance['at_once_source'])} "
                f"({_link(allowance['evidence_url'], 'evidence')})"
            )
        rows.append(
            "<tr>"
            f'<th scope="row">{_e(op["name"])}</th>'
            f"<td>{published}</td>"
            f"<td>{_e(rate['ours'])}</td>"
            f"<td>{_e(rate['comparison'])}{notes}</td>"
            f"<td>{_e(rate['difference_from_regulations'])}</td>"
            "</tr>"
        )
    return (
        "<table><caption>Rate limits: what each operator publishes and what this project "
        "does</caption>"
        '<thead><tr><th scope="col">Operator</th><th scope="col">Published limit (operator '
        'or its data host)</th><th scope="col">This project&rsquo;s setting</th>'
        '<th scope="col">Comparison</th><th scope="col">Compared with the regulations</th>'
        f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )


def _findings_section(data: dict) -> str:
    parts = []
    for op in data["operators"]:
        if not op["findings"]:
            continue
        rows = "".join(
            "<tr>"
            f"<td>{_e(f['date'])}</td>"
            f"<td>{_e(f['kind_label'])}</td>"
            f"<td>{_e(f['summary'])}</td>"
            f"<td>{_e(f['handling'] or '')}</td>"
            f"<td>{_e('Resolved ' + f['resolved_date'] if f['resolved_date'] else 'Open')}</td>"
            f"<td>{_link(f['evidence_url'], 'evidence') if f['evidence_url'] else ''}</td>"
            "</tr>"
            for f in op["findings"]
        )
        parts.append(
            f"<table><caption>{_e(op['name'])}</caption>"
            '<thead><tr><th scope="col">Date</th><th scope="col">Type</th>'
            '<th scope="col">What was found</th><th scope="col">How this project handles it'
            '</th><th scope="col">Status</th><th scope="col">Evidence</th></tr></thead>'
            f"<tbody>{rows}</tbody></table>"
        )
    return "".join(parts) or "<p>Nothing recorded yet.</p>"


STYLE = """
:root { color-scheme: light dark; --fg: #1a1a1a; --bg: #ffffff; --muted: #555555;
  --line: #d0d0d0; --link: #0b57a4; --note: #f3f3f3; }
@media (prefers-color-scheme: dark) { :root { --fg: #ececec; --bg: #121212;
  --muted: #b0b0b0; --line: #3a3a3a; --link: #8ab4f8; --note: #1f1f1f; } }
body { margin: 0 auto; max-width: 72rem; padding: 1rem; font: 1rem/1.5 system-ui, sans-serif;
  color: var(--fg); background: var(--bg); }
a { color: var(--link); }
.note { background: var(--note); border-left: 4px solid var(--line); padding: 0.75rem 1rem; }
.table-wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; margin: 1rem 0 2rem; font-size: 0.95rem; }
caption { text-align: left; font-weight: 600; padding-bottom: 0.5rem; }
th, td { border: 1px solid var(--line); padding: 0.5rem; text-align: left; vertical-align: top; }
footer { border-top: 1px solid var(--line); margin-top: 2rem; padding-top: 1rem;
  color: var(--muted); }
footer ul { padding-left: 1.2rem; }
"""


def render_html(data: dict) -> str:
    links = "".join(f"<li>{_link(url, text)}</li>" for text, url in LINKS)
    vat = data["vat_rule"]
    vat_added = "".join(
        f"<li>{_e(op['name'])}: {_e(format(op['vat_not_stated']['add_percent'], 'g'))}%, decided "
        f"{_e(op['vat_not_stated']['decided'])} "
        f"({_link(op['vat_not_stated']['evidence_url'], 'evidence')})</li>"
        for op in data["operators"]
        if op["enabled"] and op["vat_not_stated"]
    )
    vat_in_price = "".join(
        f"<li>{_e(op['name'])}: decided {_e(op['vat_in_price']['decided'])} "
        f"({_link(op['vat_in_price']['evidence_url'], 'evidence')})</li>"
        for op in data["operators"]
        if op["enabled"] and op["vat_in_price"]
    )
    vat_unstated = "".join(
        f"<li>{_e(op['name'])}: decided {_e(op['vat_unstated_in_price']['decided'])} "
        f"({_link(op['vat_unstated_in_price']['evidence_url'], 'evidence')})</li>"
        for op in data["operators"]
        if op["enabled"] and op["vat_unstated_in_price"]
    )
    private = data["private_rule"]
    phrases = "".join(f"<li>{_e(p)}</li>" for p in private["phrases"])
    regulation_quotes = "".join(
        f"<li>&ldquo;{_e(q['text'])}&rdquo; ({_link(q['url'], q['source'])})</li>"
        for q in data["regulation"]["quotes"]
    )
    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Data sources and transparency: OEVM</title>
{seo.head("transparency/", "Data sources and transparency", DESCRIPTION)}
<style>{STYLE}</style>
</head>
<body>
<header>
<h1>Data sources and transparency</h1>
<p>Last reviewed: {_e(data["last_reviewed"])}. This page lists every operator source this
project uses or plans to use, how each one publishes its data, the rate limits that apply,
and what has been found while reading the data. It reports what was observed and when. It
does not say whether anyone has met their legal duties.</p>
</header>
<main>
<h2>Sources</h2>
<p>OCPI 2.2.1 says a location whose publish flag is false may not be shown on a website
or app, so those are never shown. Locations with no flag are not shown either, unless the
repository owner has recorded a decision for that operator, with the reason and date
below. A flag set to false is always respected.</p>
<div class="table-wrap">{_sources_table(data)}</div>
<h2>Access and engagement</h2>
<p>How this project has tried to reach each operator&rsquo;s data, with the date of every
step. Each status is dated by the latest check or step recorded for that operator, and
requests and responses are shown by the dates they were sent and received.
&ldquo;None recorded&rdquo; means no response has been recorded here; it says nothing about
why.
No personal names or contact details are published. Any operator can correct or reply to
an entry by <a href="{_e(REPOSITORY_URL)}/issues/new/choose">opening an issue</a>, and
replies are added to its log.</p>
<div class="table-wrap">{_engagement_table(data)}</div>
<div class="table-wrap">{_engagement_logs(data)}</div>
<h2>Rate limits</h2>
<p>{_e(data["regulation"]["summary"])}</p>
<ul>{regulation_quotes}</ul>
<p>This project never sends more than one request per second to any operator's host, keeps
within every limit an operator, or the company hosting its data, publishes with a safety
margin on top, and waits as long as
a server asks before contacting it again. Gaps are measured from the end of the previous
request and shared by every operator on the same host, unless the repository owner has
decided that a host's published limits apply to each key: then each operator keeps its gap
for its own key, and the host still gets one request at a time. Automated tests check
these rules.</p>
<div class="table-wrap">{_rate_table(data)}</div>
<h2>What has been found</h2>
<p>Differences from the OCPI 2.2.1 standard, quirks in the data and access issues, each
with the date it was seen and what this project does about it. Values that are not valid
are shown as unknown, never guessed. Only prices in pounds sterling are shown.</p>
<div class="table-wrap">{_findings_section(data)}</div>
<h2 id="vat">VAT in prices</h2>
<p>{_e(vat["summary"])}</p>
<p>{_e(vat["observed"])}</p>
<p>{_e(vat["decision"])}</p>
<ul>{vat_added or "<li>None</li>"}</ul>
<p>{_e(vat["in_price"])}</p>
<ul>{vat_in_price or "<li>None</li>"}</ul>
<p>{_e(vat["unstated_in_price"])}</p>
<ul>{vat_unstated or "<li>None</li>"}</ul>
<h2 id="private">Private and restricted chargers</h2>
<p>{_e(private["summary"])}</p>
<ul>{phrases}</ul>
<p>{_e(private["not_counted"])} See the <a href="../status/#private">feed health page</a>.</p>
<p>{_e(private["taxis"])}</p>
<h2>Latest runs</h2>
<p>The results of each daily run, with counts, problems logged and a 30-day history, are
on the <a href="../status/">feed health page</a>.</p>
</main>
<footer>
<p class="note">{_e(data["disclaimer"])}</p>
<ul>{links}</ul>
<p>This page has no cookies, no tracking and no scripts.</p>
</footer>
</body>
</html>
"""


def render_json(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def outputs() -> dict[Path, str]:
    """The page and its JSON, keyed by where they are committed."""
    data = build(load_registry())
    return {PAGE_PATH: render_html(data), JSON_PATH: render_json(data)}


def _shown(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.transparency", description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if committed files are stale")
    args = parser.parse_args(argv)

    try:
        files = outputs()
    except (RegistryError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    stale = []
    for path, text in files.items():
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == text:
            continue
        if args.check:
            stale.append(_shown(path))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            print(f"Wrote {_shown(path)}")
    if stale:
        print(
            f"Out of date: {', '.join(stale)}. Run 'uv run python -m pipeline.transparency' "
            "and commit the result.",
            file=sys.stderr,
        )
        return 1
    if args.check:
        print("Transparency page is up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

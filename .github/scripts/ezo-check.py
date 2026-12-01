"""One-off recording of EZO's data on Eco-Movement's PCPR API (temporary; removed before the
PR is ready).

Eco-Movement's email of 1 December 2026 says to send the token as "Authorization: Bearer",
where its getting started page and its earlier emails say "Authorization: Token". So:

1. One locations request with limit=1, with the scheme in the operator file (Bearer).
2. If that is refused, the same request with the other scheme.
3. With the scheme that worked: every page of up to 1000 locations and tariffs, and one
   statuses request, through the project's polite client and the operator file's limits.
4. If both schemes were not yet tried, one last locations request with limit=1 with the
   other scheme, to record whether the host takes both.

At most 9 requests, within the published limits (30 an hour for locations and tariffs, 1 per
30 seconds for statuses). Each response is saved under raw/ezo/ with the token removed, and a
summary is printed and saved to raw/summary.json. Never prints the token.
"""

import json
import os
import time
from collections import Counter
from pathlib import Path

from adapters.eco_movement import fetch_statuses
from adapters.http import FeedError, PoliteClient
from pipeline import run
from pipeline.registry import load_registry

OUT = Path("raw")
REFUSED = frozenset({400, 401, 403, 404, 405})


def counts(values) -> dict:
    return {str(k): n for k, n in Counter(values).most_common(40)}


def describe_locations(records: list[dict]) -> dict:
    evses = [e for r in records for e in (r.get("evses") or [])]
    connectors = [c for e in evses for c in (e.get("connectors") or [])]
    return {
        "records": len(records),
        "distinct_ids": len(
            {(r.get("country_code"), r.get("party_id"), r.get("id")) for r in records}
        ),
        "country_party": counts((r.get("country_code"), r.get("party_id")) for r in records),
        "publish": counts(r.get("publish") for r in records),
        "country": counts(r.get("country") for r in records),
        "city": counts(r.get("city") for r in records),
        "operator_name": counts((r.get("operator") or {}).get("name") for r in records),
        "suboperator_name": counts((r.get("suboperator") or {}).get("name") for r in records),
        "owner_name": counts((r.get("owner") or {}).get("name") for r in records),
        "time_zone": counts(r.get("time_zone") for r in records),
        "latitude_range": [
            min(
                (float((r.get("coordinates") or {}).get("latitude") or 0) for r in records),
                default=None,
            ),
            max(
                (float((r.get("coordinates") or {}).get("latitude") or 0) for r in records),
                default=None,
            ),
        ],
        "parking_type": counts(r.get("parking_type") for r in records),
        "facilities": counts(f for r in records for f in (r.get("facilities") or [])),
        "opening_times_24_7": counts(
            (r.get("opening_times") or {}).get("twentyfourseven") for r in records
        ),
        "evses": len(evses),
        "evse_status": counts(e.get("status") for e in evses),
        "evse_capabilities": counts(c for e in evses for c in (e.get("capabilities") or [])),
        "evse_parking_restrictions": counts(
            str(e.get("parking_restrictions")) for e in evses if e.get("parking_restrictions")
        ),
        "connectors": len(connectors),
        "standard": counts(c.get("standard") for c in connectors),
        "format": counts(c.get("format") for c in connectors),
        "power_type": counts(c.get("power_type") for c in connectors),
        "max_voltage": counts(c.get("max_voltage") for c in connectors),
        "max_amperage": counts(c.get("max_amperage") for c in connectors),
        "max_electric_power": counts(c.get("max_electric_power") for c in connectors),
        "tariff_ids": counts(tuple(c.get("tariff_ids") or ()) for c in connectors),
        "connectors_without_tariff_ids": sum(1 for c in connectors if not c.get("tariff_ids")),
        "fields": counts(k for r in records for k in r),
        "evse_fields": counts(k for e in evses for k in e),
        "connector_fields": counts(k for c in connectors for k in c),
    }


def describe_pages(modules: dict) -> dict:
    return {
        name: [{"url": p.url, "status": p.status_code, "headers": p.headers} for p in m.pages]
        for name, m in modules.items()
    }


def save_pages(modules: dict, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for module in modules.values():
        for number, page in enumerate(module.pages, start=1):
            path = directory / f"{module.module}_page{number}.json"
            path.write_text(json.dumps(page.to_exchange(), indent=2) + "\n", encoding="utf-8")


def probe(config, scheme: str) -> dict:
    """One locations request with limit=1 and the given scheme."""
    trial = config.model_copy(update={"auth": config.auth.model_copy(update={"scheme": scheme})})
    url = config.endpoints["locations"].url + "?limit=1&offset=0"
    with PoliteClient(
        trial, notice=lambda text: print(f"ezo probe {scheme}: {text}", flush=True)
    ) as client:
        try:
            response = client.get(url, return_at_once=REFUSED)
        except FeedError as exc:
            return {"scheme": scheme, "failed": str(exc), "events": client.events}
        found = {"scheme": scheme, "status": response.status_code, "events": client.events}
        found["x-total-count"] = response.headers.get("x-total-count")
        try:
            body = response.json()
            found["status_code"] = body.get("status_code") if isinstance(body, dict) else None
            found["status_message"] = (
                client.redact(body.get("status_message")) if isinstance(body, dict) else None
            )
        except ValueError:
            found["not_json"] = client.redact(response.text[:300])
    print(f"ezo probe {scheme}: {found}", flush=True)
    return found


operators = load_registry()
config = operators["ezo"]
if not os.environ.get(config.auth.secret_name):
    raise SystemExit(f"ezo: {config.auth.secret_name} is not set; no request made")
OUT.mkdir(exist_ok=True)
summary: dict = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
first = config.auth.scheme or "Token"
other = "Token" if first == "Bearer" else "Bearer"
summary["probes"] = [probe(config, first)]
working = first if summary["probes"][0].get("status") == 200 else None
if working is None:
    summary["probes"].append(probe(config, other))
    working = other if summary["probes"][1].get("status") == 200 else None
summary["working_scheme"] = working
if working is not None:
    use = config.model_copy(update={"auth": config.auth.model_copy(update={"scheme": working})})
    try:
        result = run.run_operator(
            use,
            page_size=1000,
            max_pages=4,
            notice=lambda text: print(f"ezo: {text}", flush=True),
        )
    except FeedError as exc:
        save_pages(exc.modules or {}, OUT / "ezo")
        summary["failed"] = str(exc)
        summary["pages"] = describe_pages(exc.modules or {})
    else:
        run.save_raw(result, OUT / "ezo")
        print(run.report(result), flush=True)
        summary.update(
            requests=result.requests,
            pages=describe_pages(result.modules),
            total_reported={n: m.total_reported for n, m in result.modules.items()},
            complete={n: m.complete for n, m in result.modules.items()},
            kept={"locations": len(result.locations), "tariffs": len(result.tariffs)},
            locations=describe_locations(result.modules["locations"].records),
            tariffs=result.modules["tariffs"].records,  # public prices, printed whole
            issues=result.issues,
        )
    with PoliteClient(
        use, notice=lambda text: print(f"ezo statuses: {text}", flush=True)
    ) as client:
        try:
            statuses = fetch_statuses(use, client, max_pages=1)
        except FeedError as exc:
            summary["statuses_failed"] = str(exc)
        else:
            save_pages(statuses.modules, OUT / "ezo")
            records = statuses.modules["statuses"].records
            summary["statuses"] = {
                "pages": describe_pages(statuses.modules),
                "records": len(records),
                "evse_status": counts(
                    e.get("status") for r in records for e in (r.get("evses") or [])
                ),
                "issues": statuses.issues,
            }
    if len(summary["probes"]) == 1:
        summary["probes"].append(probe(config, other))
summary["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
(OUT / "summary.json").write_text(
    json.dumps(summary, indent=1, default=str) + "\n", encoding="utf-8"
)
print(json.dumps(summary, indent=1, default=str))

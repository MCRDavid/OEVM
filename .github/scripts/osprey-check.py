"""One-off recording of Osprey's open data API (temporary; removed before the PR is ready).

One GET of the one address Osprey's reply of 1 December 2026 gave, through the project's
polite client, with the username and password from their secrets in an Authorization: Basic
header. The response is saved under raw/osprey/ with the username, password and header value
removed, and only a summary of its shape is printed. Never prints a credential.
"""

import json
import time
from collections import Counter
from pathlib import Path

from adapters.http import PoliteClient
from pipeline.registry import load_registry

OUT = Path("raw/osprey")
KEEP_HEADERS = (
    "content-type",
    "content-length",
    "content-encoding",
    "date",
    "link",
    "x-total-count",
    "x-limit",
    "retry-after",
    "ratelimit",
    "ratelimit-policy",
    "ratelimit-limit",
    "ratelimit-remaining",
    "ratelimit-reset",
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
    "x-ratelimit-reset",
    "cache-control",
    "last-modified",
    "etag",
)


def counts(values) -> dict:
    return {str(k): n for k, n in Counter(values).most_common(30)}


def shape(value, depth=0, max_depth=4):
    """Keys, types and list lengths, never values (apart from short scalars at the top)."""
    if isinstance(value, dict):
        if depth >= max_depth:
            return {"dict_keys": sorted(value)[:40]}
        return {k: shape(v, depth + 1, max_depth) for k, v in list(value.items())[:40]}
    if isinstance(value, list):
        first = shape(value[0], depth + 1, max_depth) if value else None
        return {"list_len": len(value), "first": first}
    if isinstance(value, str) and depth <= 2 and len(value) < 60:
        return f"str: {value}"
    if isinstance(value, (int, float, bool)) or value is None:
        return f"{type(value).__name__}: {value}"
    return type(value).__name__


def find_lists(value, path="$"):
    """Every list of objects in the body, with its path and length."""
    found = []
    if isinstance(value, dict):
        for k, v in value.items():
            found += find_lists(v, f"{path}.{k}")
    elif isinstance(value, list) and value and isinstance(value[0], dict):
        found.append((path, len(value), value))
    return found


def describe_locations(records: list[dict]) -> dict:
    evses = [e for r in records for e in (r.get("evses") or [])]
    connectors = [c for e in evses for c in (e.get("connectors") or [])]
    return {
        "records": len(records),
        "country_party": counts((r.get("country_code"), r.get("party_id")) for r in records),
        "publish": counts(r.get("publish") for r in records),
        "country": counts(r.get("country") for r in records),
        "operator_name": counts((r.get("operator") or {}).get("name") for r in records),
        "owner_present": counts(bool((r.get("owner") or {}).get("name")) for r in records),
        "time_zone": counts(r.get("time_zone") for r in records),
        "parking_type": counts(r.get("parking_type") for r in records),
        "facilities": counts(f for r in records for f in (r.get("facilities") or [])),
        "fields": counts(k for r in records for k in r),
        "evses": len(evses),
        "evse_status": counts(e.get("status") for e in evses),
        "evse_fields": counts(k for e in evses for k in e),
        "evse_parking_restrictions": counts(
            p for e in evses for p in (e.get("parking_restrictions") or [])
        ),
        "connectors": len(connectors),
        "standard": counts(c.get("standard") for c in connectors),
        "format": counts(c.get("format") for c in connectors),
        "power_type": counts(c.get("power_type") for c in connectors),
        "max_electric_power": counts(c.get("max_electric_power") for c in connectors),
        "max_voltage": counts(c.get("max_voltage") for c in connectors),
        "tariff_ids": counts(tuple(c.get("tariff_ids") or ()) for c in connectors),
        "connector_fields": counts(k for c in connectors for k in c),
    }


def describe_tariffs(records: list[dict]) -> list:
    # Tariffs are few and public prices: print them whole.
    return records


operators = load_registry()
config = operators["osprey"]
url = config.endpoints["locations"].url
OUT.mkdir(parents=True, exist_ok=True)
summary: dict = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
with PoliteClient(config, notice=lambda text: print(f"osprey: {text}", flush=True)) as client:
    response = client.get(url, return_at_once=frozenset({400, 401, 403, 404, 405}))
    headers = {k: v for k, v in response.headers.items() if k.lower() in KEEP_HEADERS}
    summary["status"] = response.status_code
    summary["headers"] = client.redact(headers)
    summary["bytes"] = len(response.content)
    try:
        body = client.redact(response.json())
    except ValueError:
        text = client.redact(response.text)
        (OUT / "response.txt").write_text(text, encoding="utf-8")
        summary["not_json"] = text[:500]
        body = None
    summary["events"] = client.events
if body is not None:
    exchange = {
        "request": {"method": "GET", "url": url},
        "response": {"status_code": summary["status"], "headers": summary["headers"], "json": body},
    }
    (OUT / "response.json").write_text(json.dumps(exchange, indent=1) + "\n", encoding="utf-8")
    summary["shape"] = shape(body)
    lists = find_lists(body)
    summary["lists"] = [(p, n) for p, n, _ in lists]
    for path, _n, records in lists:
        if any("evses" in r for r in records[:5]):
            summary[f"locations at {path}"] = describe_locations(records)
        elif any("elements" in r for r in records[:5]):
            summary[f"tariffs at {path}"] = describe_tariffs(records)
summary["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
(OUT.parent / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
print(json.dumps(summary, indent=1))

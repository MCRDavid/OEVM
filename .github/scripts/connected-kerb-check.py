"""One-off recording of Connected Kerb's API (temporary; removed before the PR is ready).

Reads every page of the charging pools and tariffs endpoints in Connected Kerb's API
documentation (read 2026-12-01), 1000 records a page, through the project's polite client
with the token from its secret in the Authorization header. If the token alone is refused
(HTTP 401 or 403), one more request tries it after "Bearer". Responses are saved under
raw/connected_kerb/ with the token removed, and only a summary of their shape is printed.
Never prints the token. Retried 2026-12-01 23:35 UTC, after the secret was added.
"""

import json
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode

from adapters.http import PoliteClient
from pipeline.registry import load_registry

OUT = Path("raw/connected_kerb")
LIMIT = 1000
MAX_PAGES = 20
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
    "access-control-allow-origin",
)
REFUSED = frozenset({400, 401, 403, 404, 405, 429})


def counts(values) -> dict:
    return {str(k): n for k, n in Counter(values).most_common(40)}


def describe_pools(records: list[dict]) -> dict:
    evses = [e for r in records for e in (r.get("evses") or [])]
    connectors = [c for e in evses for c in (e.get("connectors") or [])]
    return {
        "records": len(records),
        "country_party": counts((r.get("country_code"), r.get("party_id")) for r in records),
        "publish": counts(r.get("publish") for r in records),
        "country": counts(r.get("country") for r in records),
        "time_zone": counts(r.get("time_zone") for r in records),
        "parking_type": counts(r.get("parking_type") for r in records),
        "fields": counts(k for r in records for k in r),
        "coordinate_types": counts(
            type((r.get("coordinates") or {}).get("latitude")).__name__ for r in records
        ),
        "evses_per_pool": counts(len(r.get("evses") or []) for r in records),
        "evses": len(evses),
        "evse_status": counts(e.get("status") for e in evses),
        "evse_fields": counts(k for e in evses for k in e),
        "evse_id_none": sum(1 for e in evses if not e.get("evse_id")),
        "capabilities": counts(c for e in evses for c in (e.get("capabilities") or [])),
        "connectors": len(connectors),
        "connector_status": counts(c.get("status") for c in connectors),
        "standard": counts(c.get("standard") for c in connectors),
        "format": counts(c.get("format") for c in connectors),
        "power_type": counts(c.get("power_type") for c in connectors),
        "max_voltage_amperage": counts(
            (c.get("power_type"), c.get("max_voltage"), c.get("max_amperage")) for c in connectors
        ),
        "max_electric_power": counts(c.get("max_electric_power") for c in connectors),
        "tariff_ids": counts(
            tuple(c.get("tariff_ids") or c.get("tariif_ids") or ()) for c in connectors
        ),
        "connector_fields": counts(k for c in connectors for k in c),
    }


def read_all(client: PoliteClient, endpoint: str, name: str, summary: dict) -> list:
    records: list = []
    pages: list = []
    for page in range(1, MAX_PAGES + 1):
        url = f"{endpoint}?{urlencode({'limit': LIMIT, 'page': page})}"
        response = client.get(url, return_at_once=REFUSED)
        headers = {k: v for k, v in response.headers.items() if k.lower() in KEEP_HEADERS}
        entry = {
            "url": url,
            "status": response.status_code,
            "headers": client.redact(headers),
            "bytes": len(response.content),
        }
        pages.append(entry)
        try:
            body = client.redact(response.json())
        except ValueError:
            entry["not_json"] = client.redact(response.text)[:500]
            break
        (OUT / f"{name}_page{page}.json").write_text(
            json.dumps(
                {
                    "url": url,
                    "status": response.status_code,
                    "headers": entry["headers"],
                    "body": body,
                },
                indent=1,
            ),
            encoding="utf-8",
        )
        if response.status_code != 200 or not isinstance(body, dict):
            entry["body"] = body if len(json.dumps(body)) < 2000 else "long"
            break
        entry["top_keys"] = sorted(body)
        entry["pagination"] = body.get("pagination")
        data = body.get("data")
        if not isinstance(data, list):
            break
        records.extend(data)
        pagination = body.get("pagination") or {}
        total_pages = pagination.get("totalPages")
        if not data or (isinstance(total_pages, (int, float)) and page >= total_pages):
            break
    summary[name] = {"pages": pages, "records": len(records)}
    return records


operators = load_registry()
config = operators["connected_kerb"]
OUT.mkdir(parents=True, exist_ok=True)
summary: dict = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def notice(text: str) -> None:
    print(f"connected_kerb: {text}", flush=True)


with PoliteClient(config, notice=notice) as client:
    probe = f"{config.endpoints['tariffs'].url}?{urlencode({'limit': 1, 'page': 1})}"
    first = client.get(probe, return_at_once=REFUSED)
    summary["probe_token_alone"] = first.status_code
    summary["events"] = client.events
if first.status_code in (401, 403):
    config = config.model_copy(update={"auth": config.auth.model_copy(update={"scheme": "Bearer"})})
    summary["scheme_tried"] = "Bearer"

with PoliteClient(config, notice=notice) as client:
    tariffs = read_all(client, config.endpoints["tariffs"].url, "tariffs", summary)
    pools = read_all(client, config.endpoints["locations"].url, "pools", summary)
    summary["events"] = summary.get("events", []) + client.events

summary["pools"]["describe"] = describe_pools(pools)
summary["tariffs"]["all"] = tariffs[:60]
summary["tariff_fields"] = counts(k for t in tariffs for k in t)
summary["tariff_currency"] = counts(t.get("currency") for t in tariffs)
summary["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
(OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
print(json.dumps(summary, indent=1)[:60000])

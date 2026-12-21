"""Read Believ's public map once and keep the answers as a copy (ADR 0041).

Run only from the "Read Believ's map" workflow, started by hand, never by the daily run:

    uv run python -m pipeline.believ_map --out build/believ-copy

It reads every site, charger and connector tariff on https://charge.believ.com/map (about
4,200 requests for some 980 sites), one request at a time with the project User-Agent and
no key, and writes the answers exactly as read, gzipped, with a README giving each file's
SHA-256 and the run log. The map states no rate limit, so requests are at least 2 seconds
apart, or the seconds recorded in the operator file's map_copy decision if more. A change
to the map (a missing action, an answer that is not a list) stops the read; nothing is
written then.
"""

import argparse
import sys
from pathlib import Path

from adapters.believ import MAP_HOST, read_map, write_copy
from adapters.http import FeedError, PoliteClient
from pipeline.registry import OPERATORS_DIR, load_operator_file
from schema.operator import Auth, OperatorConfig, RateLimit

OPERATOR_ID = "believ"
DEFAULT_GAP = 2.0


class StationProgress:
    """Prints how far the read has got every 50 sites, with numbers only."""

    def page(self, module, *, pages, records, total_records=None, total_pages=None) -> None:
        if module == "sites" or (module == "stations" and records % 50 == 0):
            print(f"{module}: {records}", flush=True)

    def module_done(self, module, *, pages, records, complete) -> None:
        return None


def map_client_config(config: OperatorConfig) -> OperatorConfig:
    """The operator's settings for reading its map: no key, and the map's own gap.

    Believ's published limits are for its open data API, on another host, so they are not
    the map's; the map host gets at least 2 seconds between requests.
    """
    gap = max(DEFAULT_GAP, config.map_copy.seconds_between_requests if config.map_copy else 0)
    return config.model_copy(
        update={
            "auth": Auth(method="none"),
            "rate_limit": RateLimit(
                min_seconds_between_requests=gap, limits=[], limits_checked="unknown"
            ),
            "endpoints": {},
            "relay": None,
        }
    )


def readme(hashes: dict[str, str], made_at: str, counts: dict[str, int], log: list[str]) -> str:
    lines = [
        "# Believ: a copy of its public map, read once",
        "",
        f"Read from https://{MAP_HOST}/map by pipeline/believ_map.py, finished {made_at}, "
        "under ADR 0041. The files hold the map's answers exactly as read, gzipped. They are "
        "shown on this project's map dated as read, with every charge point status unknown.",
        "",
        f"Sites: {counts['sites']}. Sites with chargers read: {counts['stations']}. "
        f"Connector tariffs read: {counts['tariffs']}.",
        "",
        "| File | SHA-256 |",
        "|------|---------|",
        *(f"| {name} | {digest} |" for name, digest in sorted(hashes.items())),
        "",
        "## Run log",
        "",
        *(f"- {line}" for line in log or ["Nothing to report."]),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="Folder for the copy's files.")
    args = parser.parse_args(argv)
    config = load_operator_file(OPERATORS_DIR / f"{OPERATOR_ID}.yaml")
    try:
        with PoliteClient(map_client_config(config), notice=print) as client:
            copy, log = read_map(client, progress=StationProgress())
            requests = client.requests_made
    except FeedError as exc:
        print(f"Believ's map could not be read: {exc}", file=sys.stderr)
        return 1
    hashes = write_copy(copy, args.out)
    counts = {
        "sites": len(copy["sites"]["items"]),
        "stations": len(copy["stations"]["by_site"]),
        "tariffs": len(copy["tariffs"]["by_connector"]),
    }
    made_at = copy["sites"]["made_at"]
    log = [*log, f"{requests} requests to {MAP_HOST}."]
    (args.out / "README.md").write_text(readme(hashes, made_at, counts, log), encoding="utf-8")
    print(f"Wrote the copy made {made_at} to {args.out}: {counts}, {requests} requests.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

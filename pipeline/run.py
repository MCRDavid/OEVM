"""Run operator adapters.

    uv run python -m pipeline.run --fixtures
    uv run python -m pipeline.run --live chargy --max-pages 1
    uv run python -m pipeline.run --live all --log-dir logs --publish build

--fixtures replays the recorded responses in tests/fixtures/<operator>/ and never uses
the network. --live calls the operator's real feed, so use it sparingly. It only runs
for operators that are enabled in the registry, which requires their licence terms to
have been checked.

--live all fetches every enabled operator (the daily workflow). Operators that share a
host are fetched one after another; groups that share no host are fetched at the same
time, so a slow feed no longer holds up the others. Where every operator in a group has
the owner's limits_per_key decision, they are fetched together instead: each keeps its
own key's gap and they take turns at the host, one request at a time (adapters.http; the
owner's decision of 29 October 2026, ADR 0003). Where they also have limits_as_allowance,
each key keeps within its limits as an allowance and the host gets up to at_once requests
at the same time, until anything goes wrong there (where the owner has recorded
slow_only_refused_key, an HTTP 429 that names no wait slows only its own key). If one
operator fails, its failure is logged, the others are still fetched and published, and
the map keeps showing the failed operator's last good copy from --previous (the files
last published) when there is one (ADR 0018). A feed that answers with no locations at all
counts as failed while there is such a copy to show. The exit code is 3 when every failed
operator kept its last good copy, and 2 when one was left off the map, so a failure is
visible without holding back the rest. Live runs print how far each operator has got as
they go (pipeline.progress).
"""

import argparse
import json
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx

import adapters.believ
import adapters.connected_kerb
import adapters.eco_movement
import adapters.jolt
import adapters.monta
import adapters.ocpi_221
import adapters.osprey
import adapters.qwello
import adapters.roam
import adapters.sent_copy
from adapters.http import FeedError, PoliteClient, operator_hosts
from adapters.ocpi_221 import AdapterResult
from adapters.progress import NO_PROGRESS, PageProgress
from adapters.replay import ReplayTransport
from pipeline import health, publish, tariffs
from pipeline.progress import RunProgress
from pipeline.registry import ROOT, RegistryError, load_registry
from schema.models import Tariff
from schema.operator import Endpoint, OperatorConfig
from schema.runlog import MAX_ISSUE_LENGTH, RunLog

FIXTURES_DIR = ROOT / "tests" / "fixtures"
ADAPTERS = {
    "ocpi_221": adapters.ocpi_221.fetch,
    "eco_movement_pcpr": adapters.eco_movement.fetch,
    "sent_copy": adapters.sent_copy.fetch,
}
# Operators whose registry adapter is "custom", by operator id.
CUSTOM_ADAPTERS = {
    "believ": adapters.believ.fetch,
    "connected_kerb": adapters.connected_kerb.fetch,
    "jolt": adapters.jolt.fetch,
    "monta": adapters.monta.fetch,
    "osprey": adapters.osprey.fetch,
    "qwello": adapters.qwello.fetch,
    "roam": adapters.roam.fetch,
}
# Sent in place of a real key when replaying fixtures, which never reach the network.
FIXTURE_KEY = "fixture-replay-not-a-real-key"
# --live ALL_ENABLED fetches every operator that is enabled in the registry.
ALL_ENABLED = "all"
# Exit code when --live all published some operators but at least one failed and is not
# on the map.
EXIT_SOME_FAILED = 2
# Exit code when at least one operator failed and every one that failed kept its last
# good copy on the map.
EXIT_KEPT_LAST_GOOD = 3


def host_groups(configs: list[OperatorConfig]) -> list[list[OperatorConfig]]:
    """Split operators into groups that share no host, keeping the given order.

    Two operators go in the same group when they share a host, directly or through other
    operators, so no host is ever asked by two fetches at once (CLAUDE.md, rate limits).
    """
    groups: list[tuple[set[str], list[OperatorConfig]]] = []
    for config in configs:
        hosts = set(operator_hosts(config))
        members = [config]
        for group in [g for g in groups if g[0] & hosts]:
            groups.remove(group)
            hosts |= group[0]
            members = group[1] + members
        groups.append((hosts, members))
    order = {config.id: number for number, config in enumerate(configs)}
    ordered = [sorted(members, key=lambda c: order[c.id]) for _, members in groups]
    return sorted(ordered, key=lambda members: order[members[0].id])


def takes_turns(group: list[OperatorConfig]) -> bool:
    """Whether a host group's operators may be fetched together: only when every one has
    the owner's limits_per_key decision. Their client still sends the host one request at
    a time, at least SHARED_HOST_SECONDS apart, each key keeping its own gap, or at most
    at_once at a time under limits_as_allowance (adapters.http)."""
    return len(group) > 1 and all(config.limits_per_key is not None for config in group)


def at_once(group: list[OperatorConfig]) -> int:
    """Most requests a group fetched together sends its host at the same time: the number
    in the owner's limits_as_allowance decision (the same in every file on the host), or
    one at a time without it."""
    allowance = group[0].limits_as_allowance
    return 1 if allowance is None else allowance.at_once


def run_operator(
    config: OperatorConfig,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    date_from: datetime | None = None,
    page_size: int | None = None,
    max_pages: int | None = None,
    key: str | None = None,
    progress: PageProgress = NO_PROGRESS,
    notice: Callable[[str], None] = lambda _text: None,
) -> AdapterResult:
    """Fetch one operator. A FeedError raised here carries `requests`, the number made."""
    if config.adapter == "custom":
        fetch = CUSTOM_ADAPTERS.get(config.id)
        if fetch is None:
            raise FeedError(f"{config.id}: its custom adapter is not built yet")
    else:
        fetch = ADAPTERS.get(config.adapter)
        if fetch is None:
            raise FeedError(f"{config.id}: the {config.adapter} adapter is not built yet")
    with PoliteClient(
        config, transport=transport, sleep=sleep, clock=clock, key=key, notice=notice
    ) as client:
        try:
            if config.ocpi_handshake is not None:
                # The operator's token and current addresses, from its latest handshake.
                config = client.connect_handshake(config)
            result = fetch(
                config,
                client,
                date_from=date_from,
                page_size=page_size,
                max_pages=max_pages,
                progress=progress,
            )
        except FeedError as exc:
            exc.requests = client.requests_made
            raise
        result.requests = client.requests_made
        result.issues = [*client.events, *result.issues]
        return result


def report(result: AdapterResult) -> str:
    lines = [f"{result.operator_id}: fetched {result.fetched_at:%Y-%m-%dT%H:%M:%SZ}"]
    for module in result.modules.values():
        total = "unknown" if module.total_reported is None else module.total_reported
        state = "complete" if module.complete else "incomplete (page limit, or see issues)"
        pages = f"{len(module.pages)} page" + ("" if len(module.pages) == 1 else "s")
        lines.append(
            f"  {module.module}: {pages}, {len(module.records)} records of {total} reported, "
            f"{state}"
        )
    lines.append(f"  kept: {len(result.locations)} locations, {len(result.tariffs)} tariffs")
    lines.append(f"  {tariffs.summary(tariffs.price_locations(result.locations, result.tariffs))}")
    lines.append(f"  issues ({len(result.issues)}):")
    lines += [f"    - {issue}" for issue in result.issues] or ["    none"]
    return "\n".join(lines)


def save_raw(result: AdapterResult, directory: Path) -> None:
    """Write each response as a recorded exchange (credentials already removed)."""
    directory.mkdir(parents=True, exist_ok=True)
    for module in result.modules.values():
        for number, page in enumerate(module.pages, start=1):
            path = directory / f"{module.module}_page{number}.json"
            path.write_text(json.dumps(page.to_exchange(), indent=2) + "\n", encoding="utf-8")


def _shorten(text: str) -> str:
    return text if len(text) <= MAX_ISSUE_LENGTH else text[: MAX_ISSUE_LENGTH - 3] + "..."


def _module_summaries(modules: dict) -> dict:
    return {
        name: {
            "pages": len(module.pages),
            "records": len(module.records),
            "reported": module.total_reported,
            "complete": module.complete,
        }
        for name, module in modules.items()
    }


def run_log(result: AdapterResult, mode: str, related: dict[str, Tariff] | None = None) -> dict:
    """A summary of one run for the transparency page: counts and issues, never records.
    `related` holds the tariffs found in related operators' feeds (publish.related_for)."""
    log = {
        "operator": result.operator_id,
        "mode": mode,
        "fetched_at": result.fetched_at.isoformat().replace("+00:00", "Z"),
        "requests": result.requests,
        "complete": result.complete,
        "failed": False,
        "error": None,
        "modules": _module_summaries(result.modules),
        "kept": {"locations": len(result.locations), "tariffs": len(result.tariffs)},
        "health": health.health(result, related).model_dump(),
        "issues": [_shorten(issue) for issue in result.issues],
    }
    return RunLog.model_validate(log).model_dump(mode="json")


def failure_log(
    operator_id: str,
    mode: str,
    error: str,
    when: datetime,
    *,
    modules: dict | None = None,
    requests: int | None = None,
    kept_copy: tuple[datetime, int] | None = None,
) -> dict:
    """A summary of a run that stopped with an error, so the failure is visible.

    modules is what each module fetched before the error, requests how many were made,
    and kept_copy the fetch time and location count of the last good copy the map kept
    showing, if any.
    """
    log = {
        "operator": operator_id,
        "mode": mode,
        "fetched_at": _stamp(when),
        "requests": requests,
        "complete": False,
        "failed": True,
        "error": _shorten(error),
        "modules": _module_summaries(modules or {}),
        "kept": {"locations": 0, "tariffs": 0},
        "health": None,
        "issues": [_shorten(f"Run failed: {error}")],
    }
    if kept_copy is not None:
        kept_at, locations = kept_copy
        log["kept_copy"] = {"fetched_at": _stamp(kept_at), "locations": locations}
        log["issues"].append(f"The map kept showing the last good copy, fetched {_stamp(kept_at)}.")
    return RunLog.model_validate(log).model_dump(mode="json")


def _stamp(when: datetime) -> str:
    return when.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _failure_log(
    operator_id: str,
    mode: str,
    failures: dict[str, tuple[str, datetime, dict, int | None]],
    kept_copy: tuple[datetime, int] | None = None,
) -> dict:
    error, when, modules, requests = failures[operator_id]
    return failure_log(
        operator_id,
        mode,
        error,
        when,
        modules=modules,
        requests=requests,
        kept_copy=kept_copy,
    )


def write_log(directory: Path, log: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{log['operator']}.json"
    path.write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")


def save_output(result: AdapterResult, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, records in (("locations", result.locations), ("tariffs", result.tariffs)):
        data = [record.model_dump(mode="json") for record in records]
        (directory / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n", "utf-8")
    (directory / "issues.txt").write_text("\n".join(result.issues) + "\n", encoding="utf-8")


def replay_config(config: OperatorConfig, manifest: dict) -> OperatorConfig:
    """The operator file as a replay uses it. Replays never go through the relay, as the
    recordings hold the operator's own URLs, and never ask the handshake Worker: an
    operator read through a handshake is replayed at the addresses its manifest names
    under "handshake", which stand for the ones a handout gives."""
    update: dict = {"relay": None}
    if config.ocpi_handshake is not None:
        handed = manifest["handshake"]
        update["ocpi_handshake"] = None
        update["endpoints"] = {
            module: Endpoint(url=handed[f"{module}_url"], status="documented")
            for module in ("locations", "tariffs")
        }
    return config.model_copy(update=update)


def run_fixtures(operators: dict[str, OperatorConfig]) -> list[AdapterResult]:
    """Replay every fixture folder that has a manifest.json."""
    results = []
    for manifest_path in sorted(FIXTURES_DIR.glob("*/manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        date_from = manifest.get("date_from")
        config = replay_config(operators[manifest["operator"]], manifest)
        if config.sent_copy is not None:
            # A sent copy's fixture is a trimmed copy of its files, in the fixture folder.
            folder = manifest_path.parent.relative_to(ROOT).as_posix()
            files = {module: f"{folder}/{name}" for module, name in manifest["sent_copy"].items()}
            config = config.model_copy(
                update={"sent_copy": config.sent_copy.model_copy(update=files)}
            )
        results.append(
            run_operator(
                config,
                transport=ReplayTransport(manifest_path.parent),
                sleep=lambda _seconds: None,
                date_from=datetime.fromisoformat(date_from) if date_from else None,
                page_size=manifest.get("page_size"),
                max_pages=manifest.get("max_pages"),
                key=FIXTURE_KEY,
            )
        )
    return results


def last_good_copy(
    previous: list[Path], config: OperatorConfig, now: datetime
) -> tuple[publish.KeptCopy | None, str]:
    """The operator's copy to keep from the first of the --previous folders that has its
    sites, and why not when none has a copy. A copy with no sites, from a day the feed
    answered with none, is kept only when no other folder has a better one."""
    without_sites, reasons = None, []
    for folder in previous:
        copy, why = publish.last_good_copy(folder, config.id, config, now)
        if copy is not None and copy.entry.mapped:
            return copy, ""
        without_sites = without_sites or copy
        reasons += [why] if why else []
    if without_sites is not None:
        return without_sites, ""
    return None, "; ".join(dict.fromkeys(reasons)) or "no --previous files were given"


def refuse_an_empty_answer(
    result: AdapterResult, config: OperatorConfig, previous: list[Path]
) -> None:
    """Raise FeedError when a feed answers with no location records at all while the map
    has a copy of its sites to keep, so the copy stays, dated, for as long as any other
    failed fetch would keep it (ADR 0018). Without such a copy the answer stands."""
    locations = result.modules.get("locations")
    if locations is None or locations.records or result.locations:
        return
    copy, _why = last_good_copy(previous, config, result.fetched_at)
    if copy is None or not copy.entry.mapped:
        return
    error = FeedError(
        f"{config.id}: the feed answered with no locations; it had {copy.entry.mapped:,} on "
        f"the map when last read, {_stamp(copy.entry.fetched_at)}"
    )
    error.modules = result.modules
    error.requests = result.requests
    raise error


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.run", description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fixtures", action="store_true", help="replay recorded responses")
    mode.add_argument(
        "--live",
        metavar="OPERATOR",
        help=f"fetch one operator's real feed, or {ALL_ENABLED!r} for every enabled one",
    )
    parser.add_argument("--max-pages", type=int, help="stop after this many pages per module")
    parser.add_argument("--page-size", type=int, help="ask the server for this many records")
    parser.add_argument(
        "--date-from",
        type=datetime.fromisoformat,
        help="only records updated at or after this time, e.g. 2026-10-07T21:00:00+00:00",
    )
    parser.add_argument("--save-raw", type=Path, help="save each response here (use raw/)")
    parser.add_argument("--out", type=Path, help="save converted records here")
    parser.add_argument(
        "--publish",
        type=Path,
        metavar="DIR",
        help="merge the results and write the map files under DIR/data (not site/)",
    )
    parser.add_argument(
        "--previous",
        type=Path,
        action="append",
        default=[],
        metavar="DIR",
        help="the files last published (DIR/data); an operator that fails keeps its copy "
        "there. Give it again to name older files, used where the earlier ones have none",
    )
    parser.add_argument(
        "--log-dir",
        type=Path,
        help="save a run summary per operator here, for the transparency page",
    )
    args = parser.parse_args(argv)

    mode = "fixtures" if args.fixtures else "live"
    failed: list[str] = []
    # Why each failed operator failed, for its run log: (error, time, modules, requests).
    failures: dict[str, tuple[str, datetime, dict, int | None]] = {}
    try:
        operators = load_registry()
        if args.fixtures:
            results = run_fixtures(operators)
        else:
            if args.live == ALL_ENABLED:
                configs = [operators[i] for i in sorted(operators) if operators[i].enabled]
                if not configs:
                    raise FeedError("no operator is enabled in the registry")
            else:
                config = operators.get(args.live)
                if config is None:
                    raise FeedError(f"no operator {args.live!r} in the registry")
                if not config.enabled:
                    raise FeedError(
                        f"{config.id} is not enabled in the registry; check its licence terms first"
                    )
                configs = [config]
            progress = RunProgress(max_pages=args.max_pages)
            groups = host_groups(configs)
            progress.run_started(
                [[config.id for config in group] for group in groups],
                turns={n: at_once(group) for n, group in enumerate(groups) if takes_turns(group)},
            )
            numbers = {config.id: number for number, config in enumerate(configs, start=1)}

            def fetch_one(config: OperatorConfig) -> AdapterResult | str:
                """Fetch one operator. A failure comes back as its id."""
                try:
                    reporter = progress.operator_started(
                        config, number=numbers[config.id], count=len(configs)
                    )
                    result = run_operator(
                        config,
                        date_from=args.date_from,
                        page_size=args.page_size,
                        max_pages=args.max_pages,
                        progress=reporter,
                        notice=lambda text, i=config.id: print(f"{i}: {text}", flush=True),
                    )
                    refuse_an_empty_answer(result, config, args.previous)
                except FeedError as exc:
                    progress.operator_failed(config.id)
                    when = datetime.now(UTC)
                    failures[config.id] = (
                        str(exc),
                        when,
                        exc.modules or {},
                        getattr(exc, "requests", None),
                    )
                    if args.log_dir:
                        write_log(args.log_dir, _failure_log(config.id, mode, failures))
                    if len(configs) == 1:
                        raise
                    print(f"Error: {exc}", file=sys.stderr, flush=True)
                    return config.id
                progress.operator_done(config.id, requests=result.requests)
                return result

            def fetch_group(group: list[OperatorConfig]) -> list[AdapterResult | str]:
                """Fetch one group: one operator at a time, or together where they take
                turns at the host (takes_turns)."""
                if takes_turns(group):
                    with ThreadPoolExecutor(max_workers=len(group)) as pool:
                        return list(pool.map(fetch_one, group))
                return [fetch_one(config) for config in group]

            # Groups share no host, so they run at the same time; within a group, one
            # operator at a time, unless the owner reads every one's limits per key, when
            # their requests take turns, or as an allowance, up to at_once at a time
            # (CLAUDE.md, rate limits).
            with ThreadPoolExecutor(max_workers=len(groups)) as pool:
                outcomes = [o for group in pool.map(fetch_group, groups) for o in group]
            fetched = {o.operator_id: o for o in outcomes if not isinstance(o, str)}
            failed = [c.id for c in configs if c.id not in fetched]
            results = [fetched[c.id] for c in configs if c.id in fetched]
            progress.run_done(fetched=len(results), failed=failed)
            if not results:
                raise FeedError(f"every operator failed: {', '.join(failed)}")
    except (FeedError, RegistryError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    # Tariffs fetched in this run, by operator, for prices from a related operator's feed.
    fetched_tariffs = {result.operator_id: result.tariffs for result in results}
    for result in results:
        print(report(result))
        if args.save_raw:
            save_raw(result, args.save_raw / result.operator_id)
        if args.out:
            save_output(result, args.out / result.operator_id)
        if args.log_dir:
            config = operators[result.operator_id]
            related = publish.related_for(config, result, fetched_tariffs)
            write_log(args.log_dir, run_log(result, mode, related))
    kept: dict[str, datetime] = {}
    if not results:
        print("No fixture sets found.")
    elif args.publish:
        generated_at = max(r.fetched_at for r in results)
        copies = []
        for operator_id in failed:
            copy, why = last_good_copy(args.previous, operators[operator_id], generated_at)
            if copy is None:
                print(f"{operator_id}: no last good copy to show: {why}", file=sys.stderr)
            else:
                copies.append(copy)
        try:
            published = publish.publish(
                results,
                operators,
                args.publish,
                mode=mode,
                generated_at=generated_at,
                kept=copies,
            )
        except publish.PublishError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print("\n".join(published.report))
        kept = published.kept
        if args.log_dir:
            for copy in copies:
                write_log(
                    args.log_dir,
                    _failure_log(
                        copy.operator_id,
                        mode,
                        failures,
                        kept_copy=(copy.entry.fetched_at, copy.entry.mapped),
                    ),
                )
    left_out = [operator_id for operator_id in failed if operator_id not in kept]
    if kept:
        shown = ", ".join(f"{i} (fetched {kept[i]:%Y-%m-%d %H:%M} UTC)" for i in sorted(kept))
        print(f"Failed, so the map shows the last good copy: {shown}", file=sys.stderr)
    if left_out:
        print(f"Failed, so left out: {', '.join(left_out)}", file=sys.stderr)
        return EXIT_SOME_FAILED
    return EXIT_KEPT_LAST_GOOD if kept else 0


if __name__ == "__main__":
    sys.exit(main())

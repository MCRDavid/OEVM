"""Load and validate the operator registry (operators/*.yaml).

    uv run python -m pipeline.registry --validate

Checks every operator file against schema.operator.OperatorConfig, checks that
each id matches its file name, that any evidence files exist and that any
tariffs_from decision names operators on the same feed host, then prints a
summary. Exits with status 1 if anything is wrong.

Files whose names start with "_" (such as _template.yaml) are not operators.
"""

import argparse
import datetime as dt
import sys
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from pydantic import ValidationError

from schema.operator import OperatorConfig

# Days after a request or follow-up with no reply before the validator suggests a follow-up.
FOLLOW_UP_AFTER_DAYS = 14

ROOT = Path(__file__).resolve().parent.parent
OPERATORS_DIR = ROOT / "operators"

# libyaml's C parser reads the same files as PyYAML's pure-Python one, about ten times
# faster; the registry is read many times in tests. Fall back where PyYAML lacks libyaml.
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def load_yaml(text: str):
    """Parse YAML text as yaml.safe_load does (safe tags only)."""
    return yaml.load(text, Loader=_YAML_LOADER)


class RegistryError(Exception):
    """One or more registry files are invalid. `problems` lists each one."""

    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


def load_operator_file(path: Path) -> OperatorConfig:
    """Parse and validate one operator file. Raises ValueError or yaml.YAMLError."""
    data = load_yaml(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("the file must contain a YAML mapping of field names to values")
    return OperatorConfig.model_validate(data)


def _describe(error: dict) -> str:
    # Drop Pydantic's internal labels for union branches, such as "literal['unknown']".
    parts = [
        str(part)
        for part in error["loc"]
        if not (isinstance(part, str) and ("[" in part or part.startswith("constrained-")))
    ]
    location = ".".join(parts)
    return f"{location}: {error['msg']}" if location else error["msg"]


def load_registry(directory: Path = OPERATORS_DIR) -> dict[str, OperatorConfig]:
    """Load every operator in `directory`, keyed by id.

    Evidence file paths are checked relative to the directory's parent (the
    repository root). Raises RegistryError listing every problem found.
    """
    problems: list[str] = []
    operators: dict[str, OperatorConfig] = {}

    for path in sorted(directory.glob("*.yml")):
        problems.append(f"{path.name}: rename to .yaml so the registry picks it up")

    files = sorted(p for p in directory.glob("*.yaml") if not p.name.startswith("_"))
    if not files:
        problems.append(f"no operator files found in {directory}")

    for path in files:
        try:
            config = load_operator_file(path)
        except ValidationError as exc:
            problems.extend(f"{path.name}: {_describe(err)}" for err in exc.errors())
            continue
        except (yaml.YAMLError, ValueError) as exc:
            problems.append(f"{path.name}: {exc}")
            continue

        if config.id != path.stem:
            problems.append(f"{path.name}: id {config.id!r} must match the file name")
        files = [e.file for e in config.engagement.evidence]
        files += [e.evidence_file for e in config.engagement.log]
        if config.sent_copy is not None:
            files.append(config.sent_copy.evidence_file)
            for copy in (config.sent_copy.locations, config.sent_copy.tariffs):
                if not (directory.parent / copy).is_file():
                    problems.append(f"{path.name}: sent_copy file {copy} does not exist")
        for file in files:
            if file is None:
                continue
            if not file.startswith(f"evidence/{config.id}/"):
                problems.append(f"{path.name}: evidence file must be under evidence/{config.id}/")
            elif not (directory.parent / file).is_file():
                problems.append(f"{path.name}: evidence file {file} does not exist")
        operators[config.id] = config

    problems += _related_problems(operators)
    problems += _copies_problems(operators)
    problems += _covered_problems(operators)
    problems += _per_key_problems(operators)
    if problems:
        raise RegistryError(problems)
    return operators


def feed_hosts(config: OperatorConfig) -> set[str]:
    """The hosts this operator's feeds are published on, from its own URLs."""
    return {urlsplit(url).hostname for url in config.feed_urls()} - {None}


def _related_problems(operators: dict[str, OperatorConfig]) -> list[str]:
    """Check each tariffs_from decision names known operators on the same feed host."""
    problems = []
    for config in operators.values():
        if config.tariffs_from is None:
            continue
        for other in config.tariffs_from.operators:
            if other not in operators:
                problems.append(f"{config.id}.yaml: tariffs_from names unknown operator {other!r}")
            elif not feed_hosts(config) & feed_hosts(operators[other]):
                problems.append(
                    f"{config.id}.yaml: tariffs_from names {other!r}, whose feeds are not on "
                    "the same host as this operator's"
                )
    return problems


def _copies_problems(operators: dict[str, OperatorConfig]) -> list[str]:
    """Check each own_feed_over_copies (ADR 0027) and own_sites_over_old_records (ADR 0037)
    decision names known operators."""
    return [
        f"{config.id}.yaml: own_feed_over_copies names unknown operator {other!r}"
        for config in operators.values()
        if config.own_feed_over_copies is not None
        for other in config.own_feed_over_copies.operators
        if other not in operators
    ] + [
        f"{config.id}.yaml: own_sites_over_old_records names unknown operator "
        f"{config.own_sites_over_old_records.operator!r}"
        for config in operators.values()
        if config.own_sites_over_old_records is not None
        and config.own_sites_over_old_records.operator not in operators
    ]


def _covered_problems(operators: dict[str, OperatorConfig]) -> list[str]:
    """Check each covered_by decision (ADR 0039) names known, switched-on operators."""
    problems = []
    for config in operators.values():
        if config.covered_by is None:
            continue
        for other in config.covered_by.operators:
            if other not in operators:
                problems.append(f"{config.id}.yaml: covered_by names unknown operator {other!r}")
            elif not operators[other].enabled:
                problems.append(
                    f"{config.id}.yaml: covered_by names {other!r}, which is switched off"
                )
    return problems


def _per_key_problems(operators: dict[str, OperatorConfig]) -> list[str]:
    """Check that operators sharing a feed host all read its limits per key, or none do,
    so no operator's shared gap is shortened by others' per-key gaps, and likewise that
    they all read them as an allowance with the same number of requests at once, and the
    same decision on an HTTP 429 that names no wait, or none."""
    by_host: dict[str, set[bool]] = {}
    allowances: dict[str, set[tuple[int, bool] | None]] = {}
    for config in operators.values():
        allowance = config.limits_as_allowance
        reading = allowance and (allowance.at_once, allowance.slow_only_refused_key is not None)
        for host in feed_hosts(config):
            by_host.setdefault(host, set()).add(config.limits_per_key is not None)
            allowances.setdefault(host, set()).add(reading)
    return [
        f"operators on {host} must all record limits_per_key, or none of them"
        for host, readings in sorted(by_host.items())
        if len(readings) > 1
    ] + [
        f"operators on {host} must all record limits_as_allowance with the same at_once "
        "and slow_only_refused_key, or none of them"
        for host, readings in sorted(allowances.items())
        if len(readings) > 1
    ]


def warnings_for(config: OperatorConfig, today: dt.date | None = None) -> list[str]:
    """Things that are allowed but should be fixed when possible."""
    today = today or dt.date.today()
    engagement = config.engagement
    warnings = []
    for evidence in engagement.evidence:
        if evidence.date == "unknown":
            where = evidence.url or evidence.file
            warnings.append(f"{config.id}: evidence {where} has no date; add the date checked")
    if engagement.as_of is None:
        warnings.append(
            f"{config.id}: no dated status yet; record a page_checked or feed_searched entry "
            "in engagement.log"
        )
    sent = engagement.last_sent()
    if sent is not None and engagement.awaiting_reply():
        waited = (today - sent.date).days
        if waited >= FOLLOW_UP_AFTER_DAYS:
            warnings.append(
                f"{config.id}: no reply recorded {waited} days after the {sent.date} "
                f"{sent.action.replace('_', ' ')}; consider a follow-up"
            )
    return warnings


def summary(operators: dict[str, OperatorConfig], today: dt.date | None = None) -> str:
    enabled = sum(1 for c in operators.values() if c.enabled)
    lines = [
        f"Operator registry is valid: {len(operators)} operators, {enabled} enabled.",
        "",
        f"{'id':<30} {'adapter':<18} {'engagement':<28} {'as of':<11} {'enabled':<8} secret_name",
    ]
    for config in operators.values():
        as_of = config.engagement.as_of
        lines.append(
            f"{config.id:<30} {config.adapter:<18} {config.engagement.status:<28} "
            f"{as_of or '-'!s:<11} {'yes' if config.enabled else 'no':<8} "
            f"{config.auth.secret_name or '-'}"
        )

    needs_secret = [
        f"{c.id} ({' and '.join(c.auth.secret_names)})"
        for c in operators.values()
        if c.enabled and c.auth.secret_names
    ]
    if needs_secret:
        lines += [
            "",
            "Enabled operators that need a GitHub Actions secret: " + ", ".join(needs_secret),
        ]
    relayed = [
        f"{c.id} (secrets {c.relay.url_variable} and {c.relay.secret_name})"
        for c in operators.values()
        if c.enabled and c.relay
    ]
    if relayed:
        lines += ["Enabled operators fetched through the relay: " + ", ".join(relayed)]
    related = [
        f"{c.id} (from {', '.join(c.tariffs_from.operators)})"
        for c in operators.values()
        if c.enabled and c.tariffs_from
    ]
    if related:
        lines += ["Enabled operators priced from related operators' tariffs: " + ", ".join(related)]

    warnings = [w for c in operators.values() for w in warnings_for(c, today)]
    if warnings:
        lines += ["", f"Warnings ({len(warnings)}):"] + [f"  - {w}" for w in warnings]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline.registry", description="Operator registry tools."
    )
    parser.add_argument(
        "--validate", action="store_true", help="validate every operator file and print a summary"
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=OPERATORS_DIR,
        help="registry directory (default: operators/)",
    )
    args = parser.parse_args(argv)
    if not args.validate:
        parser.print_help()
        return 2

    try:
        operators = load_registry(args.dir)
    except RegistryError as exc:
        print(f"Operator registry is NOT valid ({len(exc.problems)} problems):", file=sys.stderr)
        for problem in exc.problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print(summary(operators))
    return 0


if __name__ == "__main__":
    sys.exit(main())

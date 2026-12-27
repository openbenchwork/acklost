"""Command-line interface for Acklost."""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .execution import execute_plan
from .reporting import build_payload, export_payload
from .scenarios import SCENARIOS, SCENARIOS_BY_NAME, Scenario, scenario_manifest
from .tools import (
    fallocate_shim,
    fusermount_bin,
    lazyfs_bin,
    qdrant_bin,
    runtime_dir,
    weaviate_bin,
)

EMBEDDED_PACKAGES = {
    "chroma": "chromadb",
    "lancedb": "lancedb",
    "sqlite_vec": "sqlite_vec",
    "zvec": "zvec",
    "zvec_flush": "zvec",
    "sqlite_full": None,
    "sqlite_off": None,
}


def preflight(scenarios: Sequence[Scenario]) -> list[str]:
    problems: list[str] = []
    if not lazyfs_bin().is_file():
        problems.append(f"missing LazyFS binary: {lazyfs_bin()} (run experiments/setup_lazyfs.sh)")
    if not Path("/dev/fuse").exists():
        problems.append("/dev/fuse is not available; FUSE mounts are required")
    if shutil.which(fusermount_bin()) is None:
        problems.append(f"{fusermount_bin()} not found; install fuse3")
    engines = {scenario.engine for scenario in scenarios}
    if any(engine.startswith("zvec") for engine in engines) and not fallocate_shim().is_file():
        problems.append(
            f"missing fallocate shim: {fallocate_shim()} (run experiments/setup_lazyfs.sh)"
        )
    if "qdrant" in engines and not qdrant_bin().is_file():
        problems.append(f"missing qdrant binary: {qdrant_bin()} (run experiments/fetch_engines.sh)")
    if "weaviate" in engines and not weaviate_bin().is_file():
        problems.append(
            f"missing weaviate binary: {weaviate_bin()} (run experiments/fetch_engines.sh)"
        )
    for engine in sorted(engines):
        package = EMBEDDED_PACKAGES.get(engine)
        if package and importlib.util.find_spec(package) is None:
            problems.append(f"missing Python package {package!r} for engine {engine!r} (install [engines])")
    return problems


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="acklost",
        description="Power-loss durability trials for vector stores via LazyFS.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    list_parser = sub.add_parser("list", help="List scenarios and claimed promises.")
    list_parser.add_argument("--json", action="store_true", dest="as_json")
    list_parser.add_argument("--manifest", help="Write scenario manifest JSON.")

    sub.add_parser("check-tools", help="Check LazyFS, FUSE, engine binaries, and Python packages.")

    run_parser = sub.add_parser("run", help="Run power-cut trials and export reports.")
    run_parser.add_argument("--scenario", action="append", dest="scenarios")
    run_parser.add_argument("--trials", type=int, default=None, help="Override trial count for all selected scenarios.")
    run_parser.add_argument("--records", type=int, default=None, help="Override records per trial for all selected scenarios.")
    run_parser.add_argument("--runtime-dir", default=None)
    run_parser.add_argument("--keep-failures", action="store_true")
    run_parser.add_argument("--json-out")
    run_parser.add_argument("--csv-out")
    run_parser.add_argument("--md-out")
    run_parser.add_argument("--quiet", action="store_true")
    return parser


def _select_scenarios(names: Sequence[str] | None) -> list[Scenario] | None:
    if not names:
        return list(SCENARIOS)
    selected: list[Scenario] = []
    for name in names:
        if name not in SCENARIOS_BY_NAME:
            print(f"error: unknown scenario {name!r}; choices: {', '.join(SCENARIOS_BY_NAME)}", file=sys.stderr)
            return None
        selected.append(SCENARIOS_BY_NAME[name])
    return selected


def _cmd_list(args: argparse.Namespace) -> int:
    payload = scenario_manifest()
    if args.manifest:
        target = Path(args.manifest)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        for item in payload:
            claim = item["claim"]
            print(
                f"{item['name']:16} {item['engine']:14} trials~{item['report_trials']:<3} "
                f"records={item['records']:<3} delay={item['delay_s']:<4} "
                f"claim={claim['strength']:20} expected={item['expected']:11} {item['title']}"
            )
        print(f"\n{len(payload)} scenario(s)")
    return 0


def _cmd_check_tools(_args: argparse.Namespace) -> int:
    checks: list[tuple[str, bool, str]] = [
        ("lazyfs", lazyfs_bin().is_file(), str(lazyfs_bin())),
        ("fallocate_shim", fallocate_shim().is_file(), str(fallocate_shim())),
        ("qdrant", qdrant_bin().is_file(), str(qdrant_bin())),
        ("weaviate", weaviate_bin().is_file(), str(weaviate_bin())),
        ("fusermount", shutil.which(fusermount_bin()) is not None, str(fusermount_bin())),
        ("/dev/fuse", Path("/dev/fuse").exists(), "/dev/fuse"),
    ]
    for package in ("chromadb", "lancedb", "sqlite_vec", "zvec"):
        checks.append((package, importlib.util.find_spec(package) is not None, "python import"))
    ok = True
    for name, available, location in checks:
        state = "ok" if available else "MISSING"
        if not available:
            ok = False
        print(f"{name:16} {state:8} {location}")
    return 0 if ok else 1


def _cmd_run(args: argparse.Namespace) -> int:
    scenarios = _select_scenarios(args.scenarios)
    if scenarios is None:
        return 2
    if args.trials is not None and args.trials < 1:
        print("error: --trials must be at least 1", file=sys.stderr)
        return 2
    if args.records is not None and args.records < 1:
        print("error: --records must be at least 1", file=sys.stderr)
        return 2
    problems = preflight(scenarios)
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 2
    if args.records is not None:
        scenarios = [
            Scenario(
                **{
                    **scenario.__dict__,
                    "records": args.records,
                }
            )
            for scenario in scenarios
        ]
    trials_by_scenario = {
        scenario.name: (args.trials if args.trials is not None else scenario.report_trials)
        for scenario in scenarios
    }
    runtime_root = Path(args.runtime_dir).resolve() if args.runtime_dir else runtime_dir()
    progress = None if args.quiet else (lambda message: print(message, flush=True))
    results = execute_plan(
        scenarios,
        trials_by_scenario,
        runtime_root=runtime_root,
        keep_failures=args.keep_failures,
        progress=progress,
    )
    payload = build_payload(
        [result.to_dict() for result in results],
        selected_scenarios=scenarios,
        trials_planned=trials_by_scenario,
    )
    export_payload(
        payload,
        json_path=args.json_out,
        csv_path=args.csv_out,
        md_path=args.md_out,
    )
    if not args.quiet:
        print(json.dumps(payload["criteria"], indent=2, ensure_ascii=False))
        for label, path in (("JSON", args.json_out), ("CSV", args.csv_out), ("Markdown", args.md_out)):
            if path:
                print(f"wrote {label}: {path}")
    return 0 if payload["criteria"]["success"] else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "list":
        return _cmd_list(args)
    if args.command == "check-tools":
        return _cmd_check_tools(args)
    if args.command == "run":
        return _cmd_run(args)
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

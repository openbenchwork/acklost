#!/usr/bin/env python3
"""Run the checked-in Acklost power-cut matrix and write reports/.

Writes:
  reports/trials.json    full per-trial evidence and tool provenance
  reports/summary.csv    one row per scenario
  reports/summary.md     human-readable criteria and summary table
  reports/scenarios.json scenario manifest and vendor claims
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from acklost.cli import preflight
from acklost.execution import execute_plan
from acklost.reporting import build_payload, export_payload
from acklost.scenarios import SCENARIOS, SCENARIOS_BY_NAME, scenario_manifest
from acklost.tools import runtime_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default="reports")
    parser.add_argument("--runtime-dir", default=None)
    parser.add_argument("--scenario", action="append", dest="scenarios")
    parser.add_argument("--keep-failures", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    if args.scenarios:
        unknown = [name for name in args.scenarios if name not in SCENARIOS_BY_NAME]
        if unknown:
            print(f"error: unknown scenario(s): {', '.join(unknown)}", file=sys.stderr)
            return 2
        scenarios = [SCENARIOS_BY_NAME[name] for name in args.scenarios]
    else:
        scenarios = list(SCENARIOS)

    problems = preflight(scenarios)
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 2

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    trials_by_scenario = {scenario.name: scenario.report_trials for scenario in scenarios}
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
        selected_scenarios=scenarios if args.scenarios else None,
        trials_planned=trials_by_scenario,
    )
    export_payload(
        payload,
        json_path=output_dir / "trials.json",
        csv_path=output_dir / "summary.csv",
        md_path=output_dir / "summary.md",
    )
    (output_dir / "scenarios.json").write_text(
        json.dumps(scenario_manifest(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(payload["criteria"], indent=2, ensure_ascii=False))
    print(f"wrote {output_dir}/trials.json, summary.csv, summary.md, scenarios.json")
    return 0 if payload["criteria"]["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

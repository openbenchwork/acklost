"""Execution planning helpers shared by the CLI and report experiments."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterable, Mapping

from .classification import TrialResult
from .runner import run_trial
from .scenarios import Scenario


def execute_plan(
    scenarios: Iterable[Scenario],
    trials_by_scenario: Mapping[str, int],
    *,
    runtime_root: Path,
    keep_failures: bool = False,
    progress: Callable[[str], None] | None = None,
) -> list[TrialResult]:
    results: list[TrialResult] = []
    scenario_list = list(scenarios)
    total = sum(int(trials_by_scenario.get(scenario.name, 0)) for scenario in scenario_list)
    index = 0
    for scenario in scenario_list:
        count = int(trials_by_scenario.get(scenario.name, 0))
        for trial_index in range(count):
            index += 1
            if progress:
                progress(
                    f"[{index}/{total}] {scenario.name} trial {trial_index + 1}/{count} "
                    f"({scenario.records} records, delay={scenario.delay_s}s)..."
                )
            result = run_trial(
                scenario,
                trial_index,
                runtime_root=runtime_root,
                keep_failure=keep_failures,
            )
            results.append(result)
            if progress:
                detail = f" error={result.error[:160]}" if result.error else ""
                progress(
                    f"[{index}/{total}] {scenario.name} trial {trial_index + 1}: "
                    f"{result.classification} (acked={result.acked}, present={result.present}, "
                    f"query={result.query_found}, {result.duration_s}s){detail}"
                )
    return results

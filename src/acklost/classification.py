"""Trial result model, outcome classification, aggregation, and criteria."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .scenarios import SCENARIOS_BY_NAME, Scenario

NON_DURABLE_CLASSIFICATIONS = (
    "total_loss",
    "partial_loss",
    "vector_index_incomplete",
    "vector_index_unavailable",
    "recovery_error",
)
ERROR_CLASSIFICATIONS = ("harness_error",)


@dataclass(frozen=True)
class TrialResult:
    scenario: str
    trial: int
    engine: str
    records: int
    delay_s: float
    classification: str
    durable: bool
    acked: int
    present: int
    query_found: int
    duration_s: float
    error: str | None = None
    error_excerpt: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def classify_trial(
    *,
    acked: int,
    present: int,
    query_found: int,
    verify_error: str | None = None,
    query_error: str | None = None,
    harness_error: str | None = None,
) -> tuple[str, bool]:
    if harness_error:
        return "harness_error", False
    if verify_error:
        return "recovery_error", False
    if acked <= 0:
        return "durable", True
    if present <= 0:
        return "total_loss", False
    if present < acked:
        return "partial_loss", False
    if query_found < acked:
        if query_error:
            return "vector_index_unavailable", False
        return "vector_index_incomplete", False
    return "durable", True


def summarize_scenario(scenario: Scenario, results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    rows = list(results)
    classifications = Counter(str(row["classification"]) for row in rows)
    durable_trials = sum(1 for row in rows if row["classification"] == "durable")
    harness_errors = classifications.get("harness_error", 0)
    non_durable = sum(
        1 for row in rows if row["classification"] in NON_DURABLE_CLASSIFICATIONS
    )
    acked = sum(int(row.get("acked", 0)) for row in rows)
    present = sum(int(row.get("present", 0)) for row in rows)
    query_found = sum(int(row.get("query_found", 0)) for row in rows)
    loss_trials = sum(
        1 for row in rows if row["classification"] in ("total_loss", "partial_loss")
    )
    recovery_trials = classifications.get("recovery_error", 0)
    vector_trials = classifications.get("vector_index_incomplete", 0) + classifications.get(
        "vector_index_unavailable", 0
    )
    if not rows:
        verdict = "not_run"
        claim_status = "not_tested"
    elif harness_errors:
        verdict = "harness_error"
        claim_status = "inconclusive"
    elif non_durable == 0:
        verdict = "durable"
        if scenario.claim.strength in (
            "explicit_power_loss",
            "explicit_crash",
            "persistence",
            "commit_storage",
        ):
            claim_status = "held"
        else:
            claim_status = "observed_durable"
    else:
        verdict = "not_durable"
        if scenario.claim.strength in ("explicit_power_loss", "explicit_crash", "persistence"):
            claim_status = "broken"
        elif scenario.claim.strength == "commit_storage":
            claim_status = "challenged"
        else:
            claim_status = "observed_loss"
    return {
        "scenario": scenario.name,
        "engine": scenario.engine,
        "kind": scenario.kind,
        "title": scenario.title,
        "expected": scenario.expected,
        "claim_strength": scenario.claim.strength,
        "claim_url": scenario.claim.url,
        "issue": scenario.issue,
        "records_per_trial": scenario.records,
        "delay_s": scenario.delay_s,
        "trials": len(rows),
        "durable_trials": durable_trials,
        "non_durable_trials": non_durable,
        "loss_trials": loss_trials,
        "recovery_error_trials": recovery_trials,
        "vector_index_failure_trials": vector_trials,
        "harness_errors": harness_errors,
        "durability_rate": round(durable_trials / len(rows), 4) if rows else 0.0,
        "acked_records": acked,
        "present_records": present,
        "query_found_records": query_found,
        "missing_records": acked - present,
        "unsearchable_present_records": max(0, present - query_found),
        "classifications": dict(sorted(classifications.items())),
        "verdict": verdict,
        "claim_status": claim_status,
    }


def evaluate_criteria(
    scenario_summaries: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    full = scenario_summaries.get("sqlite_full", {})
    off = scenario_summaries.get("sqlite_off", {})
    weaviate = scenario_summaries.get("weaviate", {})
    weaviate_flush = scenario_summaries.get("weaviate_flush", {})

    control_full_ok = (
        int(full.get("trials", 0)) > 0
        and int(full.get("durable_trials", 0)) == int(full.get("trials", 0))
        and int(full.get("harness_errors", 0)) == 0
    )
    control_off_ok = (
        int(off.get("trials", 0)) > 0
        and int(off.get("durable_trials", 0)) == 0
        and int(off.get("non_durable_trials", 0)) > 0
        and int(off.get("harness_errors", 0)) == 0
    )
    weaviate_reproduced = (
        int(weaviate.get("trials", 0)) > 0
        and int(weaviate.get("non_durable_trials", 0)) > 0
        and int(weaviate.get("harness_errors", 0)) == 0
    )

    additional_broken: list[str] = []
    additional_scenarios: list[str] = []
    challenged_commit: list[str] = []
    for name, summary in scenario_summaries.items():
        if name in ("sqlite_full", "sqlite_off", "weaviate", "weaviate_flush"):
            continue
        if int(summary.get("trials", 0)) == 0 or int(summary.get("harness_errors", 0)) > 0:
            continue
        if int(summary.get("non_durable_trials", 0)) <= 0:
            continue
        strength = str(summary.get("claim_strength", ""))
        engine_name = str(summary.get("engine", name))
        family = "zvec" if engine_name.startswith("zvec") else engine_name
        if strength in ("explicit_power_loss", "explicit_crash", "persistence"):
            additional_broken.append(family)
            additional_scenarios.append(str(name))
        elif strength == "commit_storage":
            challenged_commit.append(family)

    harness_errors = sum(int(item.get("harness_errors", 0)) for item in scenario_summaries.values())
    trials = sum(int(item.get("trials", 0)) for item in scenario_summaries.values())
    criteria = {
        "control_sync_full_durable": control_full_ok,
        "control_sync_off_loses": control_off_ok,
        "weaviate_report_reproduced": weaviate_reproduced,
        "weaviate_flush_variant_non_durable": int(weaviate_flush.get("non_durable_trials", 0))
        > 0,
        "additional_broken_promises": sorted(dict.fromkeys(additional_broken)),
        "additional_broken_promise_scenarios": sorted(dict.fromkeys(additional_scenarios)),
        "challenged_commit_claims": sorted(dict.fromkeys(challenged_commit)),
        "one_more_broken_promise_confirmed": len(additional_broken) >= 1,
        "harness_errors": harness_errors,
        "total_trials": trials,
    }
    criteria["success"] = (
        control_full_ok
        and control_off_ok
        and weaviate_reproduced
        and criteria["one_more_broken_promise_confirmed"]
        and harness_errors == 0
    )
    return criteria


def aggregate_scenarios(results: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for result in results:
        grouped.setdefault(str(result["scenario"]), []).append(result)
    summaries: dict[str, Any] = {}
    for name in sorted(set(grouped) | set(SCENARIOS_BY_NAME)):
        scenario = SCENARIOS_BY_NAME.get(name)
        if scenario is None:
            continue
        summaries[name] = summarize_scenario(scenario, grouped.get(name, []))
    return {
        "scenarios": summaries,
        "criteria": evaluate_criteria(summaries),
    }

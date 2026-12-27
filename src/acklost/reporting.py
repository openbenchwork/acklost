"""Tool provenance, report summaries, and JSON/CSV/Markdown export."""

from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import json
import platform
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import __version__
from .classification import aggregate_scenarios
from .scenarios import PINNED_VERSIONS, SCENARIOS, Scenario, scenario_manifest
from .tools import fallocate_shim, lazyfs_bin, qdrant_bin, weaviate_bin


def _sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def collect_tool_info() -> dict[str, Any]:
    packages: dict[str, str | None] = {}
    for name in ("chromadb", "lancedb", "sqlite-vec", "zvec", "pytest", "ruff"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    binaries = {}
    for label, path in (
        ("lazyfs", lazyfs_bin()),
        ("fallocate_shim", fallocate_shim()),
        ("qdrant", qdrant_bin()),
        ("weaviate", weaviate_bin()),
    ):
        exists = path.is_file()
        binaries[label] = {
            "path": str(path),
            "exists": exists,
            "size_bytes": path.stat().st_size if exists else None,
            "sha256": _sha256(path) if exists else None,
        }
    return {
        "acklost_version": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "kernel": platform.release(),
        "pinned_versions": dict(PINNED_VERSIONS),
        "python_packages": packages,
        "binaries": binaries,
    }


def build_payload(
    results: Sequence[Mapping[str, Any]],
    *,
    selected_scenarios: Sequence[Scenario] | None = None,
    trials_planned: Mapping[str, int] | None = None,
    tool_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scenario_rows = list(selected_scenarios) if selected_scenarios is not None else list(SCENARIOS)
    result_dicts = [dict(result) for result in results]
    aggregated = aggregate_scenarios(result_dicts)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tools": tool_info or collect_tool_info(),
        "selected_scenarios": [scenario.name for scenario in scenario_rows],
        "trials_planned": dict(trials_planned or {}),
        "scenarios": scenario_manifest() if selected_scenarios is None else [item.to_dict() for item in scenario_rows],
        "summaries": aggregated["scenarios"],
        "criteria": aggregated["criteria"],
        "trials": result_dicts,
    }


def export_payload(
    payload: Mapping[str, Any],
    *,
    json_path: Path | str | None = None,
    csv_path: Path | str | None = None,
    md_path: Path | str | None = None,
) -> None:
    if json_path is not None:
        target = Path(json_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False) + "\n",
            encoding="utf-8",
        )
    if csv_path is not None:
        target = Path(csv_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                [
                    "scenario",
                    "engine",
                    "kind",
                    "trials",
                    "durable_trials",
                    "non_durable_trials",
                    "durability_rate",
                    "harness_errors",
                    "acked_records",
                    "present_records",
                    "query_found_records",
                    "missing_records",
                    "verdict",
                    "claim_strength",
                    "claim_status",
                    "classifications",
                ]
            )
            for name, summary in payload.get("summaries", {}).items():
                writer.writerow(
                    [
                        name,
                        summary["engine"],
                        summary["kind"],
                        summary["trials"],
                        summary["durable_trials"],
                        summary["non_durable_trials"],
                        summary["durability_rate"],
                        summary["harness_errors"],
                        summary["acked_records"],
                        summary["present_records"],
                        summary["query_found_records"],
                        summary["missing_records"],
                        summary["verdict"],
                        summary["claim_strength"],
                        summary["claim_status"],
                        json.dumps(summary["classifications"], sort_keys=True),
                    ]
                )
    if md_path is not None:
        target = Path(md_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(format_markdown(payload), encoding="utf-8")


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def format_markdown(payload: Mapping[str, Any]) -> str:
    tools = payload.get("tools", {})
    criteria = payload.get("criteria", {})
    summaries = payload.get("summaries", {})
    lines = [
        "# Acklost power-loss durability matrix",
        "",
        f"Generated: {payload.get('generated_at', '')}  ",
        f"Pinned versions: {json.dumps(tools.get('pinned_versions', {}), sort_keys=True)}  ",
        f"Python packages: {json.dumps(tools.get('python_packages', {}), sort_keys=True)}  ",
        f"Kernel/platform: {tools.get('kernel', '?')} / {tools.get('platform', '?')}",
        "",
        "## Success criteria",
        "",
        "| Criterion | Result |",
        "|---|---|",
        f"| SQLite control synchronous=FULL survives power cut | {criteria.get('control_sync_full_durable')} |",
        f"| SQLite control synchronous=OFF loses acknowledged commits | {criteria.get('control_sync_off_loses')} |",
        f"| Weaviate #13563 acknowledged loss reproduced | {criteria.get('weaviate_report_reproduced')} |",
        f"| Weaviate flush/wait variant non-durable | {criteria.get('weaviate_flush_variant_non_durable')} |",
        f"| Additional broken claims beyond Weaviate | {', '.join(criteria.get('additional_broken_promises', [])) or 'none'} |",
        f"| Harness errors | {criteria.get('harness_errors', 0)} |",
        f"| Total power-cut trials | {criteria.get('total_trials', 0)} |",
        f"| Overall success | **{criteria.get('success')}** |",
        "",
        "## Scenario results",
        "",
        "| Scenario | Trials | Durable | Non-durable | Harness errors | Durability rate | Acked | Present | Missing | Claim strength | Claim status | Classifications |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|",
    ]
    for name, summary in summaries.items():
        lines.append(
            f"| {name} | {summary['trials']} | {summary['durable_trials']} | "
            f"{summary['non_durable_trials']} | {summary['harness_errors']} | "
            f"{summary['durability_rate']:.2%} | {summary['acked_records']} | "
            f"{summary['present_records']} | {summary['missing_records']} | "
            f"{summary['claim_strength']} | {summary['claim_status']} | "
            f"{_cell(json.dumps(summary['classifications'], sort_keys=True))} |"
        )
    lines.extend(
        [
            "",
            "## Representative non-durable trials",
            "",
            "| Scenario | Trial | Classification | Acked | Present | Query found | Error / excerpt |",
            "|---|---:|---|---:|---:|---:|---|",
        ]
    )
    emitted: dict[str, int] = {}
    for trial in payload.get("trials", []):
        if trial.get("classification") == "durable":
            continue
        name = str(trial["scenario"])
        if emitted.get(name, 0) >= 2:
            continue
        emitted[name] = emitted.get(name, 0) + 1
        text = trial.get("error") or trial.get("error_excerpt") or ""
        lines.append(
            f"| {name} | {trial.get('trial')} | {trial.get('classification')} | "
            f"{trial.get('acked')} | {trial.get('present')} | {trial.get('query_found')} | "
            f"{_cell(text[:260])} |"
        )
    if not emitted:
        lines.append("| — | — | — | — | — | — | No non-durable trials |")
    lines.extend(
        [
            "",
            "## Claim references",
            "",
            "| Scenario | Claim strength | Source | Claim |",
            "|---|---|---|---|",
        ]
    )
    for name, summary in summaries.items():
        scenario = next((item for item in payload.get("scenarios", []) if item["name"] == name), None)
        if not scenario:
            continue
        claim = scenario["claim"]
        lines.append(
            f"| {name} | {claim['strength']} | {claim['url']} | {_cell(claim['quote'])} |"
        )
    lines.append("")
    return "\n".join(lines)

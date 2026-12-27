from __future__ import annotations

import json

from acklost.classification import TrialResult
from acklost.reporting import build_payload, collect_tool_info, export_payload, format_markdown
from acklost.scenarios import SCENARIOS, SCENARIOS_BY_NAME


def _trial(scenario_name: str, classification: str, trial: int) -> dict:
    scenario = SCENARIOS_BY_NAME[scenario_name]
    acked = scenario.records
    if classification == "durable":
        present = query = acked
        error = None
    elif classification == "total_loss":
        present = query = 0
        error = "objects lost"
    else:
        present = query = 0
        error = "recovery failed"
    return TrialResult(
        scenario=scenario_name,
        trial=trial,
        engine=scenario.engine,
        records=scenario.records,
        delay_s=scenario.delay_s,
        classification=classification,
        durable=classification == "durable",
        acked=acked,
        present=present,
        query_found=query,
        duration_s=0.5,
        error=error,
        error_excerpt=error,
        details={"missing_sample": []},
    ).to_dict()


def test_collect_tool_info_shape():
    info = collect_tool_info()
    assert info["acklost_version"] == "0.1.0"
    assert info["python_packages"]
    assert set(info["binaries"]) == {"lazyfs", "fallocate_shim", "qdrant", "weaviate"}
    assert info["pinned_versions"]["zvec"] == "0.9.0"


def test_build_payload_and_export(tmp_path):
    results = [
        _trial("sqlite_full", "durable", 0),
        _trial("sqlite_off", "total_loss", 0),
        _trial("weaviate", "total_loss", 0),
        _trial("zvec", "recovery_error", 0),
        _trial("lancedb", "recovery_error", 0),
        _trial("qdrant", "durable", 0),
    ]
    payload = build_payload(
        results,
        selected_scenarios=list(SCENARIOS),
        trials_planned={"sqlite_full": 1},
    )
    assert payload["criteria"]["success"] is True
    assert payload["criteria"]["additional_broken_promises"] == ["zvec"]
    assert payload["criteria"]["challenged_commit_claims"] == ["lancedb"]
    assert payload["summaries"]["weaviate"]["claim_status"] == "broken"
    assert payload["summaries"]["qdrant"]["claim_status"] == "held"
    assert payload["trials"][0]["scenario"] == "sqlite_full"
    assert payload["trials_planned"] == {"sqlite_full": 1}

    json_path = tmp_path / "trials.json"
    csv_path = tmp_path / "summary.csv"
    md_path = tmp_path / "summary.md"
    export_payload(payload, json_path=json_path, csv_path=csv_path, md_path=md_path)
    saved = json.loads(json_path.read_text())
    assert saved["criteria"]["success"] is True
    assert len(saved["trials"]) == 6
    csv_text = csv_path.read_text()
    assert "scenario,engine,kind,trials" in csv_text
    assert "weaviate" in csv_text
    assert "zvec" in csv_text
    markdown = md_path.read_text()
    assert "# Acklost power-loss durability matrix" in markdown
    assert "SQLite control synchronous=FULL survives power cut | True" in markdown
    assert "Additional broken claims beyond Weaviate | zvec" in markdown
    assert "Representative non-durable trials" in markdown
    assert "Claim references" in markdown
    assert "Each write operation is immediately persisted" in markdown
    assert markdown == format_markdown(payload)


def test_export_only_selected_outputs(tmp_path):
    payload = build_payload([_trial("sqlite_full", "durable", 0)])
    export_payload(payload, md_path=tmp_path / "only.md")
    assert (tmp_path / "only.md").exists()
    assert not (tmp_path / "trials.json").exists()

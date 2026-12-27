from __future__ import annotations

from acklost.classification import (
    TrialResult,
    aggregate_scenarios,
    classify_trial,
    evaluate_criteria,
    summarize_scenario,
)
from acklost.scenarios import SCENARIOS_BY_NAME


def _result(
    scenario: str,
    classification: str,
    *,
    acked: int = 16,
    present: int = 16,
    query_found: int = 16,
) -> dict:
    return TrialResult(
        scenario=scenario,
        trial=0,
        engine=SCENARIOS_BY_NAME[scenario].engine,
        records=acked,
        delay_s=0.0,
        classification=classification,
        durable=classification == "durable",
        acked=acked,
        present=present,
        query_found=query_found,
        duration_s=1.0,
    ).to_dict()


def test_classify_trial_outcomes():
    assert classify_trial(acked=16, present=16, query_found=16) == ("durable", True)
    assert classify_trial(acked=16, present=0, query_found=0) == ("total_loss", False)
    assert classify_trial(acked=16, present=8, query_found=8) == ("partial_loss", False)
    assert classify_trial(acked=16, present=16, query_found=16, query_error="boom") == (
        "durable",
        True,
    )
    assert classify_trial(acked=16, present=16, query_found=8) == (
        "vector_index_incomplete",
        False,
    )
    assert classify_trial(acked=16, present=16, query_found=8, query_error="index missing") == (
        "vector_index_unavailable",
        False,
    )
    assert classify_trial(acked=16, present=0, query_found=0, verify_error="open failed") == (
        "recovery_error",
        False,
    )
    assert classify_trial(acked=0, present=0, query_found=0, harness_error="setup failed") == (
        "harness_error",
        False,
    )
    assert classify_trial(acked=0, present=0, query_found=0) == ("durable", True)


def test_summarize_scenario_verdicts():
    scenario = SCENARIOS_BY_NAME["weaviate"]
    rows = [_result("weaviate", "total_loss", acked=200, present=0, query_found=0)] * 2
    summary = summarize_scenario(scenario, rows)
    assert summary["trials"] == 2
    assert summary["durable_trials"] == 0
    assert summary["non_durable_trials"] == 2
    assert summary["missing_records"] == 400
    assert summary["classifications"] == {"total_loss": 2}
    assert summary["verdict"] == "not_durable"
    assert summary["claim_status"] == "broken"

    healthy = summarize_scenario(
        SCENARIOS_BY_NAME["qdrant"], [_result("qdrant", "durable")] * 3
    )
    assert healthy["durability_rate"] == 1.0
    assert healthy["verdict"] == "durable"
    assert healthy["claim_status"] == "held"

    challenged = summarize_scenario(
        SCENARIOS_BY_NAME["lancedb"],
        [_result("lancedb", "recovery_error", present=0, query_found=0)],
    )
    assert challenged["claim_status"] == "challenged"

    inconclusive = summarize_scenario(
        SCENARIOS_BY_NAME["chroma"],
        [_result("chroma", "harness_error", acked=0, present=0, query_found=0)],
    )
    assert inconclusive["verdict"] == "harness_error"
    assert inconclusive["claim_status"] == "inconclusive"
    assert summarize_scenario(SCENARIOS_BY_NAME["chroma"], [])["verdict"] == "not_run"


def _summaries(
    *,
    full="durable",
    off="total_loss",
    weaviate="total_loss",
    weaviate_flush="total_loss",
    zvec="recovery_error",
    lancedb="recovery_error",
) -> dict[str, dict]:
    rows = [
        _result("sqlite_full", full),
        _result("sqlite_off", off),
        _result("weaviate", weaviate, acked=200, present=0, query_found=0),
        _result("weaviate_flush", weaviate_flush, acked=200, present=0, query_found=0),
        _result("zvec", zvec, acked=32, present=0, query_found=0),
        _result("zvec_flush", zvec, acked=32, present=0, query_found=0),
        _result("lancedb", lancedb, acked=32, present=0, query_found=0),
        _result("qdrant", "durable", acked=32, present=32, query_found=32),
        _result("chroma", "durable", acked=32, present=32, query_found=32),
        _result("sqlite_vec", "durable", acked=32, present=32, query_found=32),
    ]
    aggregated = aggregate_scenarios(rows)
    return aggregated["scenarios"]


def test_evaluate_criteria_success_and_failure_modes():
    good = _summaries()
    criteria = evaluate_criteria(good)
    assert criteria["control_sync_full_durable"] is True
    assert criteria["control_sync_off_loses"] is True
    assert criteria["weaviate_report_reproduced"] is True
    assert criteria["weaviate_flush_variant_non_durable"] is True
    assert criteria["additional_broken_promises"] == ["zvec"]
    assert criteria["additional_broken_promise_scenarios"] == ["zvec", "zvec_flush"]
    assert criteria["challenged_commit_claims"] == ["lancedb"]
    assert criteria["harness_errors"] == 0
    assert criteria["total_trials"] == 10
    assert criteria["success"] is True

    # Full-sync control failing invalidates the rig.
    bad_full = evaluate_criteria(_summaries(full="total_loss", off="total_loss"))
    assert bad_full["control_sync_full_durable"] is False
    assert bad_full["success"] is False

    # Negative control accidentally durable also invalidates the rig.
    bad_off = evaluate_criteria(_summaries(off="durable"))
    assert bad_off["control_sync_off_loses"] is False
    assert bad_off["success"] is False

    # Weaviate must reproduce acknowledged loss.
    no_weaviate = evaluate_criteria(_summaries(weaviate="durable", weaviate_flush="durable"))
    assert no_weaviate["weaviate_report_reproduced"] is False
    assert no_weaviate["success"] is False

    # A second broken explicit promise is required besides Weaviate.
    only_weaviate = evaluate_criteria(_summaries(zvec="durable", lancedb="durable"))
    assert only_weaviate["additional_broken_promises"] == []
    assert only_weaviate["one_more_broken_promise_confirmed"] is False
    assert only_weaviate["success"] is False

    # A different explicit engine failing can satisfy the additional-promise criterion.
    qdrant_broken = _summaries(zvec="durable")
    rows = [
        _result("sqlite_full", "durable"),
        _result("sqlite_off", "total_loss"),
        _result("weaviate", "total_loss", acked=200, present=0, query_found=0),
        _result("qdrant", "total_loss", acked=32, present=0, query_found=0),
    ]
    qdrant_broken = aggregate_scenarios(rows)["scenarios"]
    criteria = evaluate_criteria(qdrant_broken)
    assert criteria["additional_broken_promises"] == ["qdrant"]
    assert criteria["success"] is True

    # Harness errors are never passes.
    with_harness = _summaries()
    with_harness["chroma"]["harness_errors"] = 1
    assert evaluate_criteria(with_harness)["success"] is False

from __future__ import annotations

from acklost.scenarios import PINNED_VERSIONS, SCENARIOS, SCENARIOS_BY_NAME, scenario_manifest


def test_scenario_manifest_is_complete_and_unique():
    assert len(SCENARIOS) == 10
    assert len(SCENARIOS_BY_NAME) == 10
    manifest = scenario_manifest()
    assert len(manifest) == 10
    names = [item["name"] for item in manifest]
    assert len(set(names)) == 10
    assert {item["engine"] for item in manifest} == {
        "sqlite_full",
        "sqlite_off",
        "qdrant",
        "weaviate",
        "chroma",
        "lancedb",
        "sqlite_vec",
        "zvec",
        "zvec_flush",
    }
    for item in manifest:
        assert item["records"] > 0
        assert item["report_trials"] > 0
        assert item["title"]
        assert item["claim"]["quote"]
        assert item["claim"]["url"].startswith("https://")


def test_controls_and_explicit_claims():
    full = SCENARIOS_BY_NAME["sqlite_full"]
    off = SCENARIOS_BY_NAME["sqlite_off"]
    assert full.kind == off.kind == "control"
    assert full.expected == "durable"
    assert off.expected == "loss"
    assert full.claim.strength == "control"

    qdrant = SCENARIOS_BY_NAME["qdrant"]
    assert qdrant.claim.strength == "explicit_power_loss"
    assert "not be lost even if a power loss occurs" in qdrant.claim.quote
    assert qdrant.expected == "durable"

    weaviate = SCENARIOS_BY_NAME["weaviate"]
    assert weaviate.claim.strength == "explicit_crash"
    assert "immediately persisted" in weaviate.claim.quote
    assert weaviate.issue == "https://github.com/weaviate/weaviate/issues/13563"
    assert weaviate.records == 200
    flush = SCENARIOS_BY_NAME["weaviate_flush"]
    assert flush.delay_s == 10.0
    assert ("PERSISTENCE_MEMTABLES_FLUSH_DIRTY_AFTER_SECONDS", "5") in flush.extra_env

    chroma = SCENARIOS_BY_NAME["chroma"]
    assert chroma.claim.strength == "persistence"
    assert chroma.expected == "durable"

    zvec = SCENARIOS_BY_NAME["zvec"]
    assert zvec.claim.strength == "explicit_power_loss"
    assert "data is never lost" in zvec.claim.quote
    assert zvec.issue == "https://github.com/alibaba/zvec/issues/789"
    assert SCENARIOS_BY_NAME["zvec_flush"].claim.strength == "explicit_power_loss"

    assert SCENARIOS_BY_NAME["lancedb"].claim.strength == "commit_storage"
    assert SCENARIOS_BY_NAME["sqlite_vec"].claim.strength == "descriptive"


def test_pinned_versions_present():
    for key in ("lazyfs_commit", "qdrant", "weaviate", "chromadb", "lancedb", "sqlite-vec", "zvec"):
        assert PINNED_VERSIONS[key]

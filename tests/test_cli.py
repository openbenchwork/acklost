from __future__ import annotations

import json

from acklost.cli import main
from acklost.scenarios import scenario_manifest


def test_cli_list_and_manifest(tmp_path, capsys):
    assert main(["list"]) == 0
    output = capsys.readouterr().out
    assert "10 scenario(s)" in output
    assert "sqlite_full" in output
    assert "weaviate_flush" in output
    assert "zvec" in output

    assert main(["list", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == scenario_manifest()

    manifest = tmp_path / "scenarios.json"
    assert main(["list", "--manifest", str(manifest)]) == 0
    capsys.readouterr()
    assert json.loads(manifest.read_text()) == scenario_manifest()


def test_cli_version_and_invalid_inputs(capsys):
    try:
        main(["--version"])
    except SystemExit as exc:
        assert exc.code == 0
    else:  # pragma: no cover
        raise AssertionError("expected SystemExit")
    assert "acklost 0.1.0" in capsys.readouterr().out

    assert main(["run", "--scenario", "no-such-scenario"]) == 2
    assert "unknown scenario" in capsys.readouterr().err

    assert main(["run", "--scenario", "sqlite_full", "--trials", "0"]) == 2
    assert "--trials must be at least 1" in capsys.readouterr().err

    assert main(["run", "--scenario", "sqlite_full", "--records", "0"]) == 2
    assert "--records must be at least 1" in capsys.readouterr().err


def test_cli_check_tools_runs(capsys):
    code = main(["check-tools"])
    output = capsys.readouterr().out
    assert code in (0, 1)
    for name in ("lazyfs", "fallocate_shim", "qdrant", "weaviate", "fusermount", "/dev/fuse", "chromadb", "zvec"):
        assert name in output

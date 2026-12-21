"""The restore drill stager keeps the verifier's names bound to its script."""

from __future__ import annotations

import importlib.util
from hashlib import sha256
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "infrastructure/scripts/ops/restore_drill.py"
MANIFEST = ROOT / "infrastructure/gitops/apps/postgres-backup/restore-verification.yaml"

spec = importlib.util.spec_from_file_location("restore_drill", SCRIPT)
restore_drill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(restore_drill)


def objects(text: str) -> tuple[dict, dict]:
    docs = [doc for doc in yaml.safe_load_all(text) if doc]
    config = next(doc for doc in docs if doc["kind"] == "ConfigMap")
    job = next(doc for doc in docs if doc["kind"] == "Job")
    return config, job


def assert_bound(text: str) -> str:
    """Every name in the manifest follows the script's digest. Returns the Job name."""
    config, job = objects(text)
    digest = sha256(config["data"]["verify-restore.sh"].encode()).hexdigest()
    name = f"postgres-backup-restore-verification-v1-{digest[:12]}"
    assert config["metadata"]["name"] == name
    assert job["metadata"]["name"] == name
    assert (
        job["metadata"]["annotations"]["kubani.io/restore-contract-digest"]
        == f"sha256:{digest}"
    )
    volumes = job["spec"]["template"]["spec"]["volumes"]
    assert (
        next(v for v in volumes if v["name"] == "script")["configMap"]["name"] == name
    )
    return name


def test_staging_renames_every_object_to_the_new_digest():
    original = MANIFEST.read_text()
    before = assert_bound(original)

    staged, old_name, new_name = restore_drill.stage(original, "2027-03-01")

    assert old_name == before
    assert new_name != before
    assert assert_bound(staged) == new_name
    assert before not in staged
    config, _ = objects(staged)
    lines = config["data"]["verify-restore.sh"].splitlines()
    assert lines[0] == "#!/usr/bin/env bash"
    assert "# Restore drill: 2027-03-01" in lines


def test_a_later_drill_replaces_the_date_and_changes_the_name_again():
    first, _, first_name = restore_drill.stage(MANIFEST.read_text(), "2027-03-01")
    second, old_name, second_name = restore_drill.stage(first, "2027-06-01")

    assert old_name == first_name
    assert second_name != first_name
    assert assert_bound(second) == second_name
    script = objects(second)[0]["data"]["verify-restore.sh"]
    assert script.count("# Restore drill:") == 1
    assert "# Restore drill: 2027-06-01" in script


def test_staging_changes_nothing_but_the_date_line_and_the_names():
    original = MANIFEST.read_text()
    staged, old_name, new_name = restore_drill.stage(original, "2027-03-01")

    old_script = objects(original)[0]["data"]["verify-restore.sh"]
    new_script = objects(staged)[0]["data"]["verify-restore.sh"]
    assert new_script.replace("# Restore drill: 2027-03-01\n", "") == old_script

    old_digest = sha256(old_script.encode()).hexdigest()
    new_digest = sha256(new_script.encode()).hexdigest()
    restored = (
        staged.replace(new_name, old_name)
        .replace(f"sha256:{new_digest}", f"sha256:{old_digest}")
        .replace("    # Restore drill: 2027-03-01\n", "")
    )
    assert restored == original


def test_the_same_date_twice_is_refused():
    staged, _, _ = restore_drill.stage(MANIFEST.read_text(), "2027-03-01")
    with pytest.raises(restore_drill.DrillError, match="already staged"):
        restore_drill.stage(staged, "2027-03-01")


def test_a_manifest_whose_names_have_drifted_is_refused():
    broken = MANIFEST.read_text().replace(
        "postgres-backup-restore-verification-v1-",
        "postgres-backup-restore-verification-v1-0",
    )
    with pytest.raises(restore_drill.DrillError, match="do not match"):
        restore_drill.stage(broken, "2027-03-01")


def test_the_command_writes_the_file_and_rejects_a_bad_date(tmp_path, capsys):
    copy = tmp_path / "restore-verification.yaml"
    copy.write_text(MANIFEST.read_text())

    assert restore_drill.main(["--file", str(copy), "--date", "tomorrow"]) == 2
    assert copy.read_text() == MANIFEST.read_text()

    assert restore_drill.main(["--file", str(copy), "--date", "2027-03-01"]) == 0
    assert_bound(copy.read_text())
    assert "Nothing has run" in capsys.readouterr().out

    assert restore_drill.main(["--file", str(copy), "--date", "2027-03-01"]) == 1

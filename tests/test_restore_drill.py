"""The restore drill stager keeps the verifier's names bound to its script.

Most cases run on a manifest built here, so they hold whatever the real one
looks like. Two run on the real manifest, as it is and after a drill has
been staged on it, because staging a drill is exactly what changes it.
"""

from __future__ import annotations

import importlib.util
from hashlib import sha256
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "infrastructure/scripts/ops/restore_drill.py"
MANIFEST = ROOT / "infrastructure/gitops/apps/postgres-backup/restore-verification.yaml"
PREFIX = "postgres-backup-restore-verification-v1-"

spec = importlib.util.spec_from_file_location("restore_drill", SCRIPT)
restore_drill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(restore_drill)

TEMPLATE = """\
apiVersion: v1
kind: ConfigMap
metadata:
  name: {name}
  namespace: database
data:
  verify-restore.sh: |
{script}---
apiVersion: batch/v1
kind: Job
metadata:
  name: {name}
  namespace: database
  annotations:
    kubani.io/restore-contract-digest: sha256:{digest}
spec:
  template:
    spec:
      containers:
        - name: verify
          volumeMounts:
            - name: script
              mountPath: /scripts
      volumes:
        - name: script
          configMap:
            name: {name}
        - name: backups
          persistentVolumeClaim:
            claimName: postgres-backup-rig0
"""


def manifest(drill_date: str | None = None) -> str:
    """A small verifier manifest, undated or carrying an earlier drill's date."""
    lines = ["#!/usr/bin/env bash", "set -euo pipefail", "echo verified"]
    if drill_date:
        lines.insert(1, f"# Restore drill: {drill_date}")
    script = "".join(f"{line}\n" for line in lines)
    digest = sha256(script.encode()).hexdigest()
    indented = "".join(f"    {line}\n" for line in lines)
    return TEMPLATE.format(name=PREFIX + digest[:12], digest=digest, script=indented)


def objects(text: str) -> tuple[dict, dict]:
    docs = [doc for doc in yaml.safe_load_all(text) if doc]
    config = next(doc for doc in docs if doc["kind"] == "ConfigMap")
    job = next(doc for doc in docs if doc["kind"] == "Job")
    return config, job


def script_of(text: str) -> str:
    return objects(text)[0]["data"]["verify-restore.sh"]


def assert_bound(text: str) -> str:
    """Every name in the manifest follows the script's digest. Returns the Job name."""
    config, job = objects(text)
    digest = sha256(script_of(text).encode()).hexdigest()
    name = PREFIX + digest[:12]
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


def drill_lines(text: str) -> list[str]:
    return [
        line
        for line in script_of(text).splitlines()
        if line.startswith("# Restore drill:")
    ]


@pytest.mark.parametrize(
    "earlier", [None, "2026-12-21"], ids=["undated", "already dated"]
)
def test_staging_dates_the_script_and_renames_every_reference(earlier):
    original = manifest(earlier)
    before = assert_bound(original)

    staged, old_name, new_name = restore_drill.stage(original, "2027-03-01")

    assert old_name == before
    assert new_name != before
    assert assert_bound(staged) == new_name
    assert before not in staged
    assert script_of(staged).splitlines()[0] == "#!/usr/bin/env bash"
    assert drill_lines(staged) == ["# Restore drill: 2027-03-01"]


@pytest.mark.parametrize(
    "earlier", [None, "2026-12-21"], ids=["undated", "already dated"]
)
def test_staging_changes_only_the_date_line_and_the_references(earlier):
    original = manifest(earlier)

    staged, _, _ = restore_drill.stage(original, "2027-03-01")

    assert staged == manifest("2027-03-01")
    without_date = [
        line for line in script_of(staged).splitlines() if "Restore drill" not in line
    ]
    assert without_date == [
        line for line in script_of(original).splitlines() if "Restore drill" not in line
    ]


def test_the_date_already_staged_is_refused():
    with pytest.raises(restore_drill.DrillError, match="already staged"):
        restore_drill.stage(manifest("2027-03-01"), "2027-03-01")


@pytest.mark.parametrize(
    ("stale", "named"),
    [
        ("\nkind: ConfigMap\nmetadata:\n  name: {name}", "the ConfigMap's name"),
        ("\nkind: Job\nmetadata:\n  name: {name}", "the Job's name"),
        ("restore-contract-digest: sha256:{digest}", "annotation"),
        (
            "          configMap:\n            name: {name}",
            "the ConfigMap the Job mounts",
        ),
    ],
    ids=["ConfigMap name", "Job name", "annotation", "mounted ConfigMap"],
)
def test_one_reference_that_has_drifted_is_refused_and_named(stale, named):
    good = manifest()
    digest = sha256(script_of(good).encode()).hexdigest()
    target = stale.format(name=PREFIX + digest[:12], digest=digest)
    assert good.count(target) == 1
    broken = good.replace(target, target[:-4] + "0000")

    with pytest.raises(
        restore_drill.DrillError, match="does not match its script"
    ) as error:
        restore_drill.stage(broken, "2027-03-01")

    assert named in str(error.value)
    assert str(error.value).count(" is ") == 1, "only the drifted reference is reported"


def test_a_manifest_without_the_job_is_refused():
    only_config = manifest().split("---\n")[0]
    with pytest.raises(restore_drill.DrillError, match="expected one ConfigMap"):
        restore_drill.stage(only_config, "2027-03-01")


def test_the_command_writes_the_file_and_rejects_a_bad_date(tmp_path, capsys):
    copy = tmp_path / "restore-verification.yaml"
    copy.write_text(manifest())

    assert restore_drill.main(["--file", str(copy), "--date", "tomorrow"]) == 2
    assert copy.read_text() == manifest()

    assert restore_drill.main(["--file", str(copy), "--date", "2027-03-01"]) == 0
    assert copy.read_text() == manifest("2027-03-01")
    assert "Nothing has run" in capsys.readouterr().out

    assert restore_drill.main(["--file", str(copy), "--date", "2027-03-01"]) == 1
    assert copy.read_text() == manifest("2027-03-01")


def test_a_refused_manifest_is_not_written(tmp_path):
    copy = tmp_path / "restore-verification.yaml"
    broken = manifest().replace(
        "restore-contract-digest: sha256:", "restore-contract-digest: sha256:0"
    )
    copy.write_text(broken)

    assert restore_drill.main(["--file", str(copy), "--date", "2027-03-01"]) == 1
    assert copy.read_text() == broken


def test_the_real_manifest_is_bound_to_its_script():
    """Holds before a drill is staged and after."""
    assert_bound(MANIFEST.read_text())
    restore_drill.check(MANIFEST.read_text())


def test_the_real_manifest_can_be_staged_twice_running():
    """The second pass is the manifest as a staged drill leaves it."""
    text = MANIFEST.read_text()
    earlier = [line.split(": ")[1] for line in drill_lines(text)]
    dates = [
        day for day in ("2099-01-01", "2099-01-02", "2099-01-03") if day not in earlier
    ]

    names = {assert_bound(text)}
    for day in dates[:2]:
        text, old_name, new_name = restore_drill.stage(text, day)
        assert old_name in names and new_name not in names
        assert assert_bound(text) == new_name
        assert drill_lines(text) == [f"# Restore drill: {day}"]
        names.add(new_name)

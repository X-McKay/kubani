"""secret_value.py never reports a failed read as a result, and never shows a value.

SOPS and kubectl are replaced by stand-ins on PATH. The stand-in for SOPS
treats a file's values as already decrypted, so no key is involved.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "infrastructure/scripts/ops/secret_value.py"

FIRST = "first-fixture-value"
OTHER = "other-fixture-value"

SOPS_STUB = """\
import json, os, sys, yaml

if os.environ.get("STUB_SOPS_FAIL"):
    sys.stderr.write("stub: failed to get the data key\\n")
    sys.exit(128)
if not os.path.isfile(os.environ.get("SOPS_AGE_KEY_FILE", "")):
    sys.stderr.write("stub: no key file\\n")
    sys.exit(128)

args = sys.argv[1:]
if args[:2] == ["-d", "--extract"]:
    section, key = json.loads("[" + args[2].replace("][", ",")[1:-1] + "]")
    doc = yaml.safe_load(open(args[3]))
    if key not in (doc.get(section) or {}):
        sys.stderr.write("stub: component not found\\n")
        sys.exit(1)
    sys.stdout.write(doc[section][key])
elif args[:1] == ["set"]:
    if os.environ.get("STUB_SOPS_SET_FAIL"):
        sys.exit(1)
    section, key = json.loads("[" + args[2].replace("][", ",")[1:-1] + "]")
    doc = yaml.safe_load(open(args[1]))
    doc.setdefault(section, {})[key] = json.loads(args[3])
    yaml.safe_dump(doc, open(args[1], "w"), sort_keys=False)
else:
    sys.exit(64)
"""

KUBECTL_STUB = """\
import os, sys

if os.environ.get("STUB_KUBECTL_FAIL"):
    sys.stderr.write('Error from server (NotFound): secrets "demo" not found\\n')
    sys.exit(1)
sys.stdout.write(open(os.environ["STUB_KUBECTL_JSON"]).read())
"""


def secret(tmp_path: Path, name: str, **sections: dict) -> Path:
    path = tmp_path / f"{name}.enc.yaml"
    doc = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name}}
    doc.update(sections)
    doc["sops"] = {"age": [], "mac": "stub"}
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    return path


@pytest.fixture
def run(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("sops", SOPS_STUB), ("kubectl", KUBECTL_STUB)):
        stub = bin_dir / name
        stub.write_text(f"#!{sys.executable}\n{body}")
        stub.chmod(0o755)
    key = tmp_path / "stand-in-key.txt"
    key.write_text("not a key\n")
    cluster = tmp_path / "cluster.json"
    cluster.write_text(
        json.dumps({"data": {"token": base64.b64encode(FIRST.encode()).decode()}})
    )

    def call(*args: str, **extra: str) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.update(
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            SOPS_AGE_KEY_FILE=str(key),
            STUB_KUBECTL_JSON=str(cluster),
        )
        env.update(extra)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            capture_output=True,
            text=True,
            env=env,
        )
        shown = result.stdout + result.stderr
        assert FIRST not in shown and OTHER not in shown, "a value was displayed"
        return result

    return call


def test_compare_says_match_or_differ(run, tmp_path):
    same = secret(tmp_path, "same", stringData={"token": FIRST})
    changed = secret(tmp_path, "changed", stringData={"token": OTHER})

    matched = run("compare", same, "token", "demo", "demo")
    assert (matched.returncode, matched.stdout.strip()) == (0, "match")

    differed = run("compare", changed, "token", "demo", "demo")
    assert (differed.returncode, differed.stdout.strip()) == (1, "differ")


def test_two_failed_reads_are_an_error_not_a_match(run, tmp_path):
    file = secret(tmp_path, "same", stringData={"token": FIRST})

    result = run(
        "compare",
        file,
        "token",
        "demo",
        "demo",
        STUB_SOPS_FAIL="1",
        STUB_KUBECTL_FAIL="1",
    )

    assert result.returncode == 2
    assert result.stdout == ""
    assert "ERROR" in result.stderr


def test_a_failed_read_on_either_side_is_an_error(run, tmp_path):
    file = secret(tmp_path, "same", stringData={"token": FIRST})

    for extra in ({"STUB_SOPS_FAIL": "1"}, {"STUB_KUBECTL_FAIL": "1"}):
        result = run("compare", file, "token", "demo", "demo", **extra)
        assert (result.returncode, result.stdout) == (2, "")

    missing_in_file = run("compare", file, "tokne", "demo", "demo", "token")
    assert (missing_in_file.returncode, missing_in_file.stdout) == (2, "")
    assert "has no key tokne" in missing_in_file.stderr

    missing_in_cluster = run("compare", file, "token", "demo", "demo", "tokne")
    assert (missing_in_cluster.returncode, missing_in_cluster.stdout) == (2, "")
    assert "has no key tokne" in missing_in_cluster.stderr


def test_a_value_under_data_is_compared_decoded(run, tmp_path):
    encoded = base64.b64encode(FIRST.encode()).decode()
    file = secret(tmp_path, "encoded", data={"token": encoded})

    result = run("compare", file, "token", "demo", "demo")

    assert (result.returncode, result.stdout.strip()) == (0, "match")


def test_a_key_with_a_dot_needs_no_escaping(run, tmp_path):
    file = secret(tmp_path, "dotted", stringData={"config.yml": FIRST})

    result = run("compare", file, "config.yml", "demo", "demo", "token")

    assert (result.returncode, result.stdout.strip()) == (0, "match")


def test_compare_files_uses_each_files_own_key_name(run, tmp_path):
    first = secret(tmp_path, "first", stringData={"password": FIRST})
    second = secret(tmp_path, "second", stringData={"postgres-password": FIRST})
    third = secret(tmp_path, "third", stringData={"postgres-password": OTHER})

    assert (
        run("compare-files", first, "password", second, "postgres-password").returncode
        == 0
    )
    assert (
        run("compare-files", first, "password", third, "postgres-password").returncode
        == 1
    )


def test_copy_sets_the_second_file_from_the_first(run, tmp_path):
    first = secret(tmp_path, "first", stringData={"password": FIRST})
    second = secret(tmp_path, "second", stringData={"postgres-password": OTHER})

    result = run("copy", first, "password", second, "postgres-password")

    assert result.returncode == 0
    assert result.stdout.startswith("copied:")
    assert (
        yaml.safe_load(second.read_text())["stringData"]["postgres-password"] == FIRST
    )


@pytest.mark.parametrize(
    ("source_key", "extra"),
    [
        ("pasword", {}),
        ("password", {"STUB_SOPS_FAIL": "1"}),
        ("blank", {}),
        ("password", {"STUB_SOPS_SET_FAIL": "1"}),
    ],
    ids=["missing source key", "decrypt fails", "empty source value", "write fails"],
)
def test_a_copy_that_cannot_be_made_leaves_the_second_file_untouched(
    run, tmp_path, source_key, extra
):
    first = secret(tmp_path, "first", stringData={"password": FIRST, "blank": ""})
    second = secret(tmp_path, "second", stringData={"postgres-password": OTHER})
    before = second.read_bytes()

    result = run("copy", first, source_key, second, "postgres-password", **extra)

    assert result.returncode == 2
    assert result.stdout == ""
    assert second.read_bytes() == before


def test_generate_writes_forty_letters_and_digits(run, tmp_path):
    file = secret(tmp_path, "fresh", stringData={"token": OTHER})

    result = run("generate", file, "token")

    assert result.returncode == 0
    value = yaml.safe_load(file.read_text())["stringData"]["token"]
    assert len(value) == 40 and value.isalnum() and value.isascii()
    assert value not in result.stdout + result.stderr


def test_check_names_an_empty_key_without_showing_the_others(run, tmp_path):
    whole = secret(tmp_path, "whole", stringData={"token": FIRST})
    holed = secret(tmp_path, "holed", stringData={"token": FIRST, "blank": ""})

    assert run("check", whole).stdout.split() == ["token:", "set"]

    result = run("check", holed)
    assert result.returncode == 1
    assert "blank: EMPTY" in result.stdout


def test_a_file_that_is_not_an_encrypted_secret_is_refused(run, tmp_path):
    plain = tmp_path / "plain.yaml"
    plain.write_text(yaml.safe_dump({"kind": "Secret", "stringData": {"token": FIRST}}))

    result = run("check", plain)

    assert result.returncode == 2
    assert "is not encrypted" in result.stderr


def test_a_missing_age_key_is_an_error(run, tmp_path):
    file = secret(tmp_path, "same", stringData={"token": FIRST})

    result = run(
        "compare", file, "token", "demo", "demo", SOPS_AGE_KEY_FILE="/nonexistent"
    )

    assert result.returncode == 2
    assert "no age key" in result.stderr

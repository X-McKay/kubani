"""secret_value.py never reports a failed read as a result, and never shows a value.

SOPS and kubectl are replaced by stand-ins on PATH. The stand-in for SOPS
treats a file's values as already decrypted, so no key is involved. It
records the arguments of every call, and it takes a value for `set` only on
standard input.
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

args = sys.argv[1:]
with open(os.environ["STUB_SOPS_CALLS"], "a") as calls:
    calls.write(json.dumps(args) + "\\n")

if os.environ.get("STUB_SOPS_FAIL"):
    sys.stderr.write("stub: failed to get the data key\\n")
    sys.exit(128)
if not os.path.isfile(os.environ.get("SOPS_AGE_KEY_FILE", "")):
    sys.stderr.write("stub: no key file\\n")
    sys.exit(128)

written = os.environ["STUB_SOPS_CALLS"] + ".written"


def split(index):
    return json.loads("[" + index.replace("][", ",")[1:-1] + "]")


if args[:2] == ["-d", "--extract"]:
    if os.environ.get("STUB_SOPS_READ_BACK_FAIL") and os.path.exists(written):
        sys.stderr.write("stub: failed to get the data key\\n")
        sys.exit(128)
    section, key = split(args[2])
    doc = yaml.safe_load(open(args[3]))
    if key not in (doc.get(section) or {}):
        sys.stderr.write("stub: component not found\\n")
        sys.exit(1)
    sys.stdout.write(doc[section][key])
elif args == ["set", "--help"]:
    old = os.environ.get("STUB_SOPS_OLD")
    sys.stdout.write("sops set" if old else "sops set\\n   --value-stdin\\n")
elif args[:2] == ["set", "--value-stdin"] and len(args) == 4:
    if os.environ.get("STUB_SOPS_OLD"):
        sys.stderr.write("stub: flag provided but not defined\\n")
        sys.exit(1)
    if os.environ.get("STUB_SOPS_SET_FAIL"):
        sys.exit(1)
    section, key = split(args[3])
    value = json.loads(sys.stdin.read())
    if os.environ.get("STUB_SOPS_SET_WRONG"):
        value = "not what was asked for"
    doc = yaml.safe_load(open(args[2]))
    doc.setdefault(section, {})[key] = value
    yaml.safe_dump(doc, open(args[2], "w"), sort_keys=False)
    open(written, "w").close()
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

    calls = tmp_path / "state" / "sops-calls"
    calls.parent.mkdir()

    def call(*args: str, **extra: str) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.update(
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            SOPS_AGE_KEY_FILE=str(key),
            STUB_KUBECTL_JSON=str(cluster),
            STUB_SOPS_CALLS=str(calls),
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

    call.sops_arguments = lambda: calls.read_text() if calls.exists() else ""
    return call


def secrets_in(directory: Path) -> list[str]:
    """Every file beside the Secrets, hidden ones included."""
    return sorted(path.name for path in directory.glob("*.yaml")) + sorted(
        path.name for path in directory.glob(".*")
    )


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
    second.chmod(0o640)
    beside = secrets_in(tmp_path)

    result = run("copy", first, "password", second, "postgres-password")

    assert result.returncode == 0
    assert result.stdout.startswith("copied:")
    assert (
        yaml.safe_load(second.read_text())["stringData"]["postgres-password"] == FIRST
    )
    assert second.stat().st_mode & 0o777 == 0o640
    assert secrets_in(tmp_path) == beside, "a working copy was left behind"


def test_copy_never_puts_the_value_in_a_command_line(run, tmp_path):
    first = secret(tmp_path, "first", stringData={"password": FIRST})
    second = secret(tmp_path, "second", stringData={"postgres-password": OTHER})

    assert run("copy", first, "password", second, "postgres-password").returncode == 0

    arguments = run.sops_arguments()
    assert '"set", "--value-stdin"' in arguments
    assert FIRST not in arguments


def test_generate_never_puts_the_value_in_a_command_line(run, tmp_path):
    file = secret(tmp_path, "fresh", stringData={"token": OTHER})

    assert run("generate", file, "token").returncode == 0

    value = yaml.safe_load(file.read_text())["stringData"]["token"]
    arguments = run.sops_arguments()
    assert '"set", "--value-stdin"' in arguments
    assert value not in arguments


@pytest.mark.parametrize("command", ["copy", "generate"])
def test_a_sops_without_value_on_stdin_is_refused(run, tmp_path, command):
    first = secret(tmp_path, "first", stringData={"password": FIRST})
    second = secret(tmp_path, "second", stringData={"password": OTHER})
    before = second.read_bytes()
    beside = secrets_in(tmp_path)
    args = (first, "password", second) if command == "copy" else (second, "password")

    result = run(command, *args, STUB_SOPS_OLD="1")

    assert result.returncode == 2
    assert result.stdout == ""
    assert "SOPS 3.11 or newer" in result.stderr
    assert second.read_bytes() == before
    assert secrets_in(tmp_path) == beside
    calls = [json.loads(line) for line in run.sops_arguments().splitlines()]
    assert [call for call in calls if call[:1] == ["set"]] == [["set", "--help"]]


@pytest.mark.parametrize(
    ("source_key", "extra"),
    [
        ("pasword", {}),
        ("password", {"STUB_SOPS_FAIL": "1"}),
        ("blank", {}),
        ("password", {"STUB_SOPS_SET_FAIL": "1"}),
        ("password", {"STUB_SOPS_READ_BACK_FAIL": "1"}),
        ("password", {"STUB_SOPS_SET_WRONG": "1"}),
    ],
    ids=[
        "missing source key",
        "decrypt fails",
        "empty source value",
        "write fails",
        "the read after the write fails",
        "the write stores something else",
    ],
)
def test_a_copy_that_cannot_be_made_leaves_the_second_file_untouched(
    run, tmp_path, source_key, extra
):
    first = secret(tmp_path, "first", stringData={"password": FIRST, "blank": ""})
    second = secret(tmp_path, "second", stringData={"postgres-password": OTHER})
    before = second.read_bytes()
    beside = secrets_in(tmp_path)

    result = run("copy", first, source_key, second, "postgres-password", **extra)

    assert result.returncode == 2
    assert result.stdout == ""
    assert second.read_bytes() == before
    assert secrets_in(tmp_path) == beside, "a working copy was left behind"


@pytest.mark.parametrize(
    "extra",
    [
        {"STUB_SOPS_SET_FAIL": "1"},
        {"STUB_SOPS_READ_BACK_FAIL": "1"},
        {"STUB_SOPS_SET_WRONG": "1"},
    ],
    ids=[
        "write fails",
        "the read after the write fails",
        "the write stores something else",
    ],
)
def test_a_generate_that_cannot_be_checked_leaves_the_file_untouched(
    run, tmp_path, extra
):
    file = secret(tmp_path, "fresh", stringData={"token": OTHER})
    before = file.read_bytes()
    beside = secrets_in(tmp_path)

    result = run("generate", file, "token", **extra)

    assert result.returncode == 2
    assert result.stdout == ""
    assert "the file is unchanged" in result.stderr
    assert file.read_bytes() == before
    assert secrets_in(tmp_path) == beside, "a working copy was left behind"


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

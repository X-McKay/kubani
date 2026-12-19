"""The Claude Code hooks under .claude/hooks behave as documented.

The pre-bash guard has its own table of cases in test-pre-bash.sh; running it
here puts it in `just test` and in CI, which run pytest. The post-edit hook is
exercised directly: it must stay quiet on valid files and exit 2 (the code that
reaches Claude) on a syntax error or an unencrypted Secret.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / ".claude/hooks"


def test_pre_bash_case_table_passes():
    proc = subprocess.run(
        ["bash", str(HOOKS / "test-pre-bash.sh")],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    assert "fail=0" in proc.stdout


def post_edit(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(HOOKS / "post-edit.sh")],
        input=json.dumps({"tool_input": {"file_path": str(path)}}),
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)},
    )


needs_uv = pytest.mark.skipif(
    shutil.which("uv") is None, reason="the YAML checks run through uv"
)


@needs_uv
def test_post_edit_accepts_multi_document_yaml(tmp_path):
    f = tmp_path / "two.yaml"
    f.write_text(
        "kind: ConfigMap\nmetadata:\n  name: a\n---\nkind: ConfigMap\nmetadata:\n  name: b\n"
    )
    proc = post_edit(f)
    assert proc.returncode == 0, proc.stderr


@needs_uv
def test_post_edit_accepts_custom_tags(tmp_path):
    f = tmp_path / "vault.yaml"
    f.write_text("value: !vault |\n  abc\n")
    proc = post_edit(f)
    assert proc.returncode == 0, proc.stderr


@needs_uv
def test_post_edit_reports_yaml_syntax_error(tmp_path):
    f = tmp_path / "bad.yaml"
    f.write_text("a: [1, 2\nb: }\n")
    proc = post_edit(f)
    assert proc.returncode == 2
    assert "YAML syntax error" in proc.stderr


@needs_uv
def test_post_edit_reports_unencrypted_secret(tmp_path):
    f = tmp_path / "secret.yaml"
    f.write_text(
        "apiVersion: v1\nkind: Secret\nmetadata:\n  name: probe\nstringData:\n  value: not-a-real-value-probe\n"
    )
    proc = post_edit(f)
    assert proc.returncode == 2
    assert "Unencrypted Kubernetes Secret" in proc.stderr


def test_post_edit_reports_json_syntax_error(tmp_path):
    f = tmp_path / "bad.json"
    f.write_text('{"a": 1,}')
    proc = post_edit(f)
    assert proc.returncode == 2
    assert "JSON syntax error" in proc.stderr


def test_post_edit_ignores_other_files(tmp_path):
    f = tmp_path / "note.md"
    f.write_text("# note\n")
    assert post_edit(f).returncode == 0

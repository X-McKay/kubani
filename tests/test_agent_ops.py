"""Agent operations tooling: offline fixtures only; no credentials, network or cluster."""

from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import py_compile
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import yaml

OPS = Path(__file__).resolve().parents[1] / "infrastructure/scripts/ops"
sys.path.insert(0, str(OPS))
from agent_ops import approve, layout, live, register, run, stage, state, sync  # noqa: E402
from test_registry_feed import build_tree  # noqa: E402
import registry_feed  # noqa: E402

_spec = importlib.util.spec_from_file_location("agent_ops_cli", OPS / "agent-ops.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

ROOT = Path(__file__).resolve().parents[1]
REPO = "example/agents"
PIN = "^https://github\\.com/example/agents/\\.github/workflows/release\\.yml@refs/tags/(?:other|sample)/v[0-9][A-Za-z0-9.+-]*$"
NAMESPACES_TEXT = """apiVersion: v1
kind: Namespace
metadata:
  name: agent-platform
---
apiVersion: v1
kind: Namespace
metadata:
  name: tenant-test
  # the pin, as the real file carries it
  annotations:
    agentplatform.io/signer-issuer: https://token.actions.githubusercontent.com
    # yamllint disable-line rule:line-length
    agentplatform.io/signer-subject-regexp: '%s'
  labels:
    agentplatform.io/tenant: tenant-test
"""
TAG = "sample/v0.2.0"
RELEASE = "sample-2026-11-09-abcdef12"
IMAGE = "registry.almckay.io/agents/sample@sha256:" + "ab" * 32
SUBJECT = f"https://github.com/{REPO}/.github/workflows/release.yml@refs/tags/{TAG}"
AGENT_BODY = """apiVersion: agentplatform.io/v1alpha1
kind: Agent
metadata:
  name: sample
  namespace: tenant-test
spec:
  owner: owner@example.invalid
  description: Sample
  identity:
    mode: agent
  capabilities:
    models: []
    mcp: []
  runtime:
    cpu: '1'
    memory: 1Gi
    ttlSeconds: 600
"""
RELEASE_DOC = {
    "apiVersion": "agentplatform.io/v1alpha1",
    "kind": "AgentRelease",
    "metadata": {"name": RELEASE, "namespace": "tenant-test"},
    "spec": {
        "agent": "sample",
        "image": IMAGE,
        "manifestSha256": "11" * 32,
        "policySha256": "22" * 32,
        "lockSha256": "33" * 32,
        "buildRevision": "c" * 40,
        "approval": {"approved": False},
    },
}
RELEASE_TEXT = yaml.safe_dump(RELEASE_DOC, sort_keys=False)
SKILL = {"name": "report-check", "digest": "sha256:" + "44" * 32, "description": "Checks a report.", "declared": True, "scripts": ["scripts/check_report.py"]}


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_root(tmp: Path, *, release_text: str | None = RELEASE_TEXT, agent_body: str = AGENT_BODY) -> Path:
    root = tmp / "repo"
    d = root / layout.AGENTS_DIR / "tenant-test/sample"
    write(d / "agent.yaml", agent_body)
    resources = ["agent.yaml"]
    if release_text is not None:
        write(d / "agentrelease.yaml", release_text)
        resources.append("agentrelease.yaml")
    write(d / "kustomization.yaml", "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n" + "".join(f"  - {r}\n" for r in resources))
    pin = {"issuer": layout.ISSUER, "subjectRegExp": PIN, "vulnExceptions": []}
    body = "\n".join("    " + line for line in json.dumps(pin, indent=2).split("\n"))
    write(root / layout.SIGNERS, "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: tenant-signers\n  namespace: kyverno\ndata:\n  tenant-test: |\n" + body + "\n")
    write(root / register.NAMESPACES, NAMESPACES_TEXT % PIN)
    write(root / layout.AGENTS_DIR / "kustomization.yaml", "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - tenant-test/sample/\n")
    return root


class FakeGit:
    """Serves `git show`, `rev-parse HEAD` and `status --porcelain` for a fake source checkout."""

    def __init__(self, files: dict[str, dict[str, str]], head: str, dirty: bool = False, origin: str | None = None):
        self.files, self.head, self.dirty, self.origin = files, head, dirty, origin

    def __call__(self, source, *args):
        if args == ("remote",):
            return "origin\n" if self.origin else ""
        if args == ("remote", "get-url", "origin"):
            return self.origin + "\n"
        if args[:2] == ("rev-parse", "HEAD"):
            return self.head + "\n"
        if args[0] == "status":
            return f" M {args[-1]}/deploy/agent.yaml\n" if self.dirty else ""
        if args[0] in ("show", "cat-file"):
            commit, path = args[-1].split(":", 1)
            try:
                content = self.files[commit][path]
            except KeyError:
                raise sync.SourceMissing("missing") from None
            return content if args[0] == "show" else "blob\n"
        raise AssertionError(args)


class LayoutTests(unittest.TestCase):
    def test_discovers_agent_and_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            dirs = layout.agent_dirs(root)
            self.assertEqual([(d.tenant, d.agent) for d in dirs], [("tenant-test", "sample")])
            d, file, doc = layout.find_release(root, RELEASE)
            self.assertEqual(file.name, "agentrelease.yaml")
            self.assertEqual(doc["spec"]["image"], IMAGE)
            with self.assertRaises(layout.LayoutError):
                layout.find_release(root, "missing")

    def test_append_resource_refuses_duplicates_and_odd_endings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            d = layout.find_agent(root, "sample")
            layout.append_resource(d, "agentrelease-v0.2.0.yaml")
            self.assertEqual(layout.kustomization_resources(d)[-1], "agentrelease-v0.2.0.yaml")
            with self.assertRaises(layout.LayoutError):
                layout.append_resource(d, "agentrelease-v0.2.0.yaml")
            d.kustomization.write_text(d.kustomization.read_text() + "commonLabels: {}\n")
            with self.assertRaises(layout.LayoutError):
                layout.append_resource(d, "x.yaml")

    def test_signer_pin_must_be_anchored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            pin = layout.signer_pin(root, "tenant-test")
            self.assertTrue(layout.subject_matches(pin, SUBJECT))
            self.assertFalse(layout.subject_matches(pin, SUBJECT.replace("sample/", "evil/")))
            with self.assertRaises(layout.LayoutError):
                layout.signer_pin(root, "tenant-none")


class SourceTests(unittest.TestCase):
    """`--source` defaults to $KUBANI_AGENT_SOURCE, and the checkout must be the repository the agents come from."""

    NEW_BODY = AGENT_BODY.replace("name: sample", "name: new-agent")

    def test_the_flag_wins_over_the_variable_and_neither_names_both(self):
        with patch.dict(os.environ, {sync.SOURCE_ENV: "/from/env"}):
            self.assertEqual(sync.source_path(Path("/from/flag")), Path("/from/flag"))
            self.assertEqual(sync.source_path(None), Path("/from/env"))
        for value in (None, "", "  "):
            with self.subTest(value=value), patch.dict(os.environ, {} if value is None else {sync.SOURCE_ENV: value}):
                if value is None:
                    os.environ.pop(sync.SOURCE_ENV, None)
                with self.assertRaises(sync.SyncError) as caught:
                    sync.source_path(None)
                self.assertEqual(caught.exception.code, "invalid-arguments")
                self.assertIn("--source", str(caught.exception))
                self.assertIn("KUBANI_AGENT_SOURCE", str(caught.exception))

    def test_origin_urls_in_every_github_form(self):
        for url in (
            "git@github.com:example/agents.git",
            "git@github.com:example/agents",
            "https://github.com/example/agents.git",
            "https://github.com/example/agents",
            "https://github.com/example/agents/",
            "https://user@github.com/example/agents.git",
            "ssh://git@github.com/example/agents.git",
        ):
            with self.subTest(url=url), patch.object(sync, "_git", FakeGit({}, "a" * 40, origin=url)):
                self.assertEqual(sync.origin_repo(Path("/src")), "example/agents")
                sync.check_origin(Path("/src"), "Example/Agents")  # GitHub names ignore case
        with patch.object(sync, "_git", FakeGit({}, "a" * 40)):
            self.assertIsNone(sync.origin_repo(Path("/src")))
            sync.check_origin(Path("/src"), REPO)  # no origin: nothing to compare
        with patch.object(sync, "_git", FakeGit({}, "a" * 40, origin="https://token-123@example.org/x/y.git")), self.assertRaises(sync.SyncError) as caught:
            sync.origin_repo(Path("/src"))
        self.assertNotIn("token-123", str(caught.exception))

    def test_sync_refuses_a_checkout_of_another_repository_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            file = root / layout.AGENTS_DIR / "tenant-test/sample/agent.yaml"
            before = file.read_bytes()
            git = FakeGit({"b" * 40: {"agents/sample/deploy/agent.yaml": AGENT_BODY}}, "b" * 40, origin="git@github.com:example/other.git")
            with patch.object(sync, "_git", git), self.assertRaises(sync.SyncError) as caught:
                sync.sync(root, "sample", Path("/src"))
            self.assertEqual(caught.exception.code, "conflict")
            self.assertEqual(
                str(caught.exception),
                "/src is a checkout of example/other, but sample is synced from example/agents; pass the checkout of example/agents (--source PATH or KUBANI_AGENT_SOURCE)",
            )
            self.assertEqual(file.read_bytes(), before)
            git.origin = "https://github.com/example/agents.git"
            with patch.object(sync, "_git", git):
                self.assertEqual(sync.sync(root, "sample", Path("/src"))["source"], {"repo": REPO, "commit": "b" * 40})

    def test_register_and_check_sync_and_stage_refuse_too(self):
        git = FakeGit({"a" * 40: {"agents/sample/deploy/agent.yaml": AGENT_BODY}, "b" * 40: {"agents/new-agent/deploy/agent.yaml": self.NEW_BODY, "agents/sample/deploy/agent.yaml": AGENT_BODY}}, "b" * 40, origin="git@github.com:example/other.git")
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            with patch.object(sync, "_git", git), self.assertRaisesRegex(sync.SyncError, "is a checkout of example/other"):
                register.register(root, "tenant-test", "example/my-agent", ["new-agent"], Path("/src"))
            self.assertFalse((root / layout.AGENTS_DIR / "tenant-test/new-agent").exists())
            with patch.object(sync, "_git", git):
                row = sync.check(root, source=Path("/src"))["agents"][0]
            self.assertEqual(row["state"], "fail")
            self.assertIn("is a checkout of example/other", row["detail"])
            with patch.object(sync, "_git", git), patch.object(stage, "download", side_effect=AssertionError("nothing is downloaded")), self.assertRaisesRegex(sync.SyncError, "is a checkout of example/other"):
                stage.stage(root, "sample", "sample/v0.1.0", source=Path("/src"))
            git.origin = "git@github.com:example/agents.git"
            with patch.object(sync, "_git", git):
                self.assertEqual(sync.check(root, source=Path("/src"))["agents"][0]["state"], "ok")

    def test_command_line_reads_the_variable_and_refuses_when_neither_is_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            git = FakeGit({"b" * 40: {"agents/sample/deploy/agent.yaml": AGENT_BODY}}, "b" * 40, origin="git@github.com:example/agents.git")
            seen = []

            def sees(source, *args):
                seen.append(source)
                return git(source, *args)

            def call(argv, env):
                out, err = io.StringIO(), io.StringIO()
                with patch.dict(os.environ, env), patch.object(sync, "_git", sees), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    os.environ.pop(sync.SOURCE_ENV, None) if sync.SOURCE_ENV not in env else None
                    code = cli.main(["--root", str(root), *argv])
                return code, json.loads(out.getvalue())

            code, document = call(["sync", "sample"], {})
            self.assertEqual((code, document["ok"], document["error"]["code"]), (2, False, "invalid-arguments"))
            self.assertIn("--source PATH", document["error"]["message"])
            self.assertIn("KUBANI_AGENT_SOURCE", document["error"]["message"])
            code, document = call(["sync", "sample"], {sync.SOURCE_ENV: "/from/env"})
            self.assertEqual((code, document["ok"]), (0, True))
            self.assertEqual(set(seen), {Path("/from/env")})
            seen.clear()
            code, document = call(["sync", "sample", "--source", "/from/flag"], {sync.SOURCE_ENV: "/from/env"})
            self.assertEqual((code, document["ok"]), (0, True))
            self.assertEqual(set(seen), {Path("/from/flag")})
            code, document = call(["register", "tenant-test", REPO, "sample"], {})
            self.assertEqual((code, document["error"]["code"]), (2, "invalid-arguments"))


class SyncTests(unittest.TestCase):
    def test_sync_writes_header_and_exact_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp), agent_body=AGENT_BODY.replace("Sample", "Sample  "))
            git = FakeGit({"a" * 40: {"agents/sample/deploy/agent.yaml": AGENT_BODY}}, "a" * 40)
            with patch.object(sync, "_git", git):
                result = sync.sync(root, "sample", Path("/src"), repo=REPO)
            self.assertFalse(result["specChanged"])
            text = (root / layout.AGENTS_DIR / "tenant-test/sample/agent.yaml").read_text()
            meta, body = sync.split(text)
            self.assertEqual(body, AGENT_BODY)
            self.assertEqual(meta["commit"], "a" * 40)
            self.assertEqual(meta["sha"], hashlib.sha256(AGENT_BODY.encode()).hexdigest())
            with patch.object(sync, "_git", git):
                check = sync.check(root)
            self.assertTrue(check["ok"])
            self.assertEqual(check["agents"][0]["state"], "ok")

    def test_sync_refuses_dirty_source_and_wrong_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            with patch.object(sync, "_git", FakeGit({}, "a" * 40, dirty=True)):
                with self.assertRaises(sync.SyncError):
                    sync.sync(root, "sample", Path("/src"), repo=REPO)
            wrong = AGENT_BODY.replace("namespace: tenant-test", "namespace: tenant-other")
            with patch.object(sync, "_git", FakeGit({"a" * 40: {"agents/sample/deploy/agent.yaml": wrong}}, "a" * 40)):
                with self.assertRaises(sync.SyncError):
                    sync.sync(root, "sample", Path("/src"), repo=REPO)
            with self.assertRaises(sync.SyncError):  # no header yet, so no repository to default to
                sync.source_repo(layout.find_agent(root, "sample"))

    def test_check_detects_unsynced_tampered_and_source_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            self.assertEqual(sync.check(root)["agents"][0]["state"], "unsynced")
            self.assertFalse(sync.check(root)["ok"])
            file = root / layout.AGENTS_DIR / "tenant-test/sample/agent.yaml"
            file.write_text(sync.header(REPO, "sample", "a" * 40, AGENT_BODY) + AGENT_BODY.replace("1Gi", "2Gi"))
            row = sync.check(root)["agents"][0]
            self.assertEqual(row["state"], "fail")
            self.assertIn("sha256", row["detail"])
            file.write_text(sync.header(REPO, "sample", "a" * 40, AGENT_BODY) + AGENT_BODY)
            git = FakeGit({"a" * 40: {"agents/sample/deploy/agent.yaml": AGENT_BODY.replace("1Gi", "3Gi")}}, "a" * 40)
            with patch.object(sync, "_git", git):
                row = sync.check(root, source=Path("/src"))["agents"][0]
            self.assertEqual(row["state"], "fail")
            newer = AGENT_BODY.replace("1Gi", "4Gi")
            git = FakeGit({"a" * 40: {"agents/sample/deploy/agent.yaml": AGENT_BODY}, "b" * 40: {"agents/sample/deploy/agent.yaml": newer}}, "b" * 40)
            with patch.object(sync, "_git", git):
                row = sync.check(root, source=Path("/src"))["agents"][0]
            self.assertEqual(row["state"], "ok")
            self.assertTrue(row["stale"])


def assets(dest: Path, **overrides) -> None:
    files = {
        "agent.yaml": AGENT_BODY,
        "agentrelease.yaml": RELEASE_TEXT,
        "policy-bundle.json": json.dumps({"agent": "sample", "tenant": "tenant-test", "release": RELEASE, "image": IMAGE}),
        "predicate.json": json.dumps({"release": RELEASE, "buildRevision": "c" * 40, "lockSha256": "33" * 32, "manifestSha256": "11" * 32, "policySha256": "22" * 32}),
        "image": IMAGE + "\n",
    }
    files.update(overrides)
    for name, text in files.items():
        write(dest / name, text)
    if "SHA256SUMS" not in overrides:
        sums = "".join(f"{hashlib.sha256((dest / n).read_bytes()).hexdigest()}  {n}\n" for n in stage.SUMMED)
        write(dest / "SHA256SUMS", sums)


class StageTests(unittest.TestCase):
    def stage(self, root, **overrides):
        def fake_download(repo, tag, dest):
            assets(dest, **overrides)

        with patch.object(stage, "download", fake_download):
            return stage.stage(root, "sample", TAG, repo=REPO)

    def test_stage_writes_verified_release_and_lists_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp), release_text=None)
            result = self.stage(root)
            file = root / layout.AGENTS_DIR / "tenant-test/sample/agentrelease-v0.2.0.yaml"
            self.assertEqual(result["release"], RELEASE)
            self.assertEqual(yaml.safe_load(file.read_text()), RELEASE_DOC)
            text = file.read_text()
            self.assertTrue(text.startswith("# yamllint disable rule:line-length\n"))
            self.assertEqual(text.count("pragma: allowlist secret"), 5)
            self.assertIn("agentrelease-v0.2.0.yaml", layout.kustomization_resources(layout.find_agent(root, "sample")))
            self.assertEqual(result["expectedSigner"], SUBJECT)

    def test_stage_refusals(self):
        approved = RELEASE_TEXT.replace("approved: false", "approved: true")
        other_image = IMAGE.replace("ab" * 32, "cd" * 32)
        cases = {
            "approved": {"agentrelease.yaml": approved},
            "image asset": {"image": other_image},
            "predicate": {"predicate.json": json.dumps({"release": RELEASE, "buildRevision": "d" * 40, "lockSha256": "33" * 32, "manifestSha256": "11" * 32, "policySha256": "22" * 32})},
            "agent differs": {"agent.yaml": AGENT_BODY.replace("1Gi", "9Gi")},
            "bundle": {"policy-bundle.json": json.dumps({"agent": "other", "tenant": "tenant-test", "release": RELEASE, "image": IMAGE})},
            "sums": {"SHA256SUMS": "0" * 64 + "  agent.yaml\n"},
        }
        for label, overrides in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                root = make_root(Path(tmp), release_text=None)
                with self.assertRaises(stage.StageError):
                    self.stage(root, **overrides)
                self.assertEqual(layout.kustomization_resources(layout.find_agent(root, "sample")), ["agent.yaml"])

    def test_stage_refuses_duplicates_bad_tags_and_unpinned_signers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            with self.assertRaises(stage.StageError):
                self.stage(root)  # RELEASE is already staged in agentrelease.yaml
            with self.assertRaises(stage.StageError):
                stage.stage(root, "sample", "other/v1.0.0", repo=REPO)
            pin_file = root / layout.SIGNERS
            pin_file.write_text(pin_file.read_text().replace("other|sample", "other"))
            root2 = make_root(Path(tmp) / "two", release_text=None)
            (root2 / layout.SIGNERS).write_text(pin_file.read_text())
            with self.assertRaises(stage.StageError):
                self.stage(root2)


def live_release(**changes) -> dict:
    obj = {
        "metadata": {"name": RELEASE, "namespace": "tenant-test", "uid": "u-1"},
        "spec": json.loads(json.dumps(RELEASE_DOC["spec"])),
        "status": {
            "conditions": [
                {"type": "PolicyDrift", "status": "False", "reason": "NoDrift"},
                {"type": "Ready", "status": "False", "reason": "NotApproved"},
                {"type": "SignatureVerified", "status": "True", "reason": "Verified"},
            ],
            "policyDigest": "sha256:" + "22" * 32,
            "policyDrift": False,
            "ready": False,
            "signatureVerified": True,
            "verifiedSigner": {"issuer": layout.ISSUER, "subject": SUBJECT, "attestations": sorted(layout.ATTESTATIONS)},
        },
    }
    for path, value in changes.items():
        node = obj
        keys = path.split(".")
        for key in keys[:-1]:
            node = node[key]
        node[keys[-1]] = value
    return obj


class FakeKube:
    def __init__(self, objects: dict | None = None, exec_results: list | None = None):
        self.objects = objects or {}
        self.exec_results = list(exec_results or [])
        self.exec_calls = []
        self.argvs = []
        self.stdins = []

    def get(self, kind, name, namespace, *, selector=None):
        return self.objects[(kind, name, namespace)]

    def exec(self, pod, namespace, container, argv, stdin, timeout):
        # What `kubectl exec` would be given: a fixed command line, then the script and the request on stdin.
        self.argvs.append(list(argv))
        self.stdins.append(stdin)
        length = int(argv[-1])
        assert stdin[:length] == (OPS / "agent_ops/remote_session.py").read_bytes()
        request = json.loads(stdin[length:])
        self.exec_calls.append(request)
        payload = self.exec_results.pop(0)
        if callable(payload):
            payload = payload(request)
        code = 2 if "error" in payload else 0
        return subprocess.CompletedProcess(argv, code, stdout=json.dumps(payload).encode(), stderr=b"")


class ApproveTests(unittest.TestCase):
    def test_gates_pass_and_each_failure_is_refused(self):
        committed = json.loads(json.dumps(RELEASE_DOC))
        pin = {"issuer": layout.ISSUER, "subjectRegExp": "^" + SUBJECT.replace(".", "\\.") + "$"}
        evidence = approve.gates(committed, live_release(), pin, REPO)
        self.assertEqual(evidence["signer"], SUBJECT)
        self.assertEqual(len(evidence["attestations"]), 5)
        failures = {
            "spec drift": {"spec.image": IMAGE.replace("ab" * 32, "cd" * 32)},
            "already approved": {"spec.approval": {"approved": True}},
            "unsigned": {"status.signatureVerified": False},
            "wrong signer": {"status.verifiedSigner.subject": SUBJECT.replace("sample/", "other/")},
            "four attestations": {"status.verifiedSigner.attestations": sorted(layout.ATTESTATIONS)[:4]},
            "drift": {"status.policyDrift": True},
            "digest": {"status.policyDigest": "sha256:" + "99" * 32},
            "ready for another reason": {"status.conditions": [
                {"type": "PolicyDrift", "status": "False", "reason": "NoDrift"},
                {"type": "Ready", "status": "False", "reason": "AgentNotReady"},
                {"type": "SignatureVerified", "status": "True", "reason": "Verified"},
            ]},
            "other object": {"metadata.name": "sample-2026-11-09-00000000"},
            "skills the file does not list": {"spec.skills": [SKILL]},
        }
        for label, changes in failures.items():
            with self.subTest(label), self.assertRaises(approve.ApproveError):
                approve.gates(committed, live_release(**changes), pin, REPO)

    def test_gates_compare_the_skills_a_release_lists(self):
        committed = json.loads(json.dumps(RELEASE_DOC))
        committed["spec"]["skills"] = [SKILL]
        pin = {"issuer": layout.ISSUER, "subjectRegExp": "^" + SUBJECT.replace(".", "\\.") + "$"}
        self.assertEqual(approve.gates(committed, live_release(**{"spec.skills": [dict(SKILL)]}), pin, REPO)["signer"], SUBJECT)
        for label, skills in (("absent", None), ("another digest", [{**SKILL, "digest": "sha256:" + "55" * 32}])):
            with self.subTest(label), self.assertRaises(approve.ApproveError) as caught:
                approve.gates(committed, live_release(**{"spec.skills": skills}), pin, REPO)
            self.assertIn("spec.skills", str(caught.exception))

    def test_an_approval_states_the_effect_its_release_requests(self):
        # The sentence of zetra platform/registry/contract/effects.json, which every approval of the effect shows.
        sentence = "effect sandbox_execute: skill scripts run inside the agent's container and can read the session's identity token"
        asks = {"capabilities": {"models": [], "mcp": [], "effects": ["sandbox_execute"]}}
        plain = {"capabilities": {"models": [], "mcp": []}}
        self.assertEqual(approve.covers({"declaration": asks}, plain), [sentence])
        self.assertEqual(approve.covers({"declaration": plain}, asks), [])  # the declaration is what the release was built from
        self.assertEqual(approve.covers({}, asks), [sentence])  # a release without one follows its Agent
        self.assertEqual(approve.covers({}, plain), [])
        with self.assertRaises(approve.ApproveError):
            approve.covers({"declaration": {"capabilities": {"effects": ["sandbox_execute", "host_execute"]}}}, plain)

    def test_approve_shows_the_effect_and_records_it_in_its_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = json.loads(json.dumps(RELEASE_DOC))
            doc["spec"]["declaration"] = {"owner": "owner@example.invalid", "identity": {"mode": "agent"}, "capabilities": {"models": [], "mcp": [], "effects": ["sandbox_execute"]}}
            root = make_root(Path(tmp), release_text=yaml.safe_dump(doc, sort_keys=False))
            kube = FakeKube({("agentrelease", RELEASE, "tenant-test"): live_release()})
            shown = io.StringIO()
            with contextlib.redirect_stderr(shown):
                result = approve.approve(root, RELEASE, repo=REPO, kube=kube)
            self.assertEqual(result["covers"], ["effect sandbox_execute: " + approve.EFFECT_STATEMENTS["sandbox_execute"]])
            self.assertIn("This approval covers effect sandbox_execute: skill scripts run inside the agent's container", shown.getvalue())
            self.assertTrue(yaml.safe_load((root / result["file"]).read_text())["spec"]["approval"]["approved"])

    def test_approve_of_a_release_without_an_effect_shows_nothing_more(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            kube = FakeKube({("agentrelease", RELEASE, "tenant-test"): live_release()})
            shown = io.StringIO()
            with contextlib.redirect_stderr(shown):
                result = approve.approve(root, RELEASE, repo=REPO, kube=kube)
            self.assertEqual((result["covers"], shown.getvalue()), ([], ""))

    def test_approve_edits_only_the_approval_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            kube = FakeKube({("agentrelease", RELEASE, "tenant-test"): live_release()})
            when = datetime(2026, 11, 9, 12, 0, 0, tzinfo=timezone.utc)
            result = approve.approve(root, RELEASE, ticket="https://example.invalid/pr/1", repo=REPO, kube=kube, now=when)
            self.assertEqual(result["approvedBy"], "owner@example.invalid")
            doc = yaml.safe_load((root / result["file"]).read_text())
            self.assertEqual(doc["spec"]["approval"], {"approved": True, "approvedBy": "owner@example.invalid", "approvedAt": "2026-11-09T12:00:00Z", "ticket": "https://example.invalid/pr/1"})
            del doc["spec"]["approval"]
            expected = json.loads(json.dumps(RELEASE_DOC))
            del expected["spec"]["approval"]
            self.assertEqual(doc, expected)
            with self.assertRaises(approve.ApproveError):
                approve.approve(root, RELEASE, repo=REPO, kube=kube)  # now committed as approved


def view(name, agent="sample", **kw):
    base = dict(name=name, agent=agent, approved=True, ready=True, signature=True, drift=False, identity_mode="agent", delegation_required=False, ready_reason="Ready")
    base.update(kw)
    return live.ReleaseView(**base)


class LiveTests(unittest.TestCase):
    def test_release_resolution(self):
        views = [view("sample-1"), view("sample-2", approved=False), view("sample-3", drift=True), view("other-1", agent="other")]
        self.assertEqual(live.resolve_release(views, "sample", None).name, "sample-1")
        with self.assertRaises(live.LiveError):
            live.resolve_release(views, "sample", "sample-2")
        with self.assertRaises(live.LiveError):
            live.resolve_release(views, "missing", None)
        views.append(view("sample-4"))
        # Two runnable releases with no approval times cannot be ordered: still a refusal.
        with self.assertRaisesRegex(live.LiveError, "do not order them; pass --release"):
            live.resolve_release(views, "sample", None)
        self.assertEqual(live.resolve_release(views, "sample", "sample-4").name, "sample-4")

    def test_newest_runnable_release_is_the_default(self):
        old = view("sample-old", approved_at="2026-11-06T16:55:03Z")
        new = view("sample-new", approved_at="2026-11-09T00:11:27Z")
        not_ready = view("sample-newest", approved_at="2026-11-10T00:00:00Z", ready=False)
        self.assertEqual(live.resolve_release([old, new, not_ready], "sample", None).name, "sample-new")
        self.assertEqual(live.resolve_release([new, old], "sample", None).name, "sample-new")
        self.assertEqual(live.resolve_release([old, new], "sample", "sample-old").name, "sample-old")  # --release still pins

    def test_unorderable_releases_are_still_refused(self):
        same = [view("a-1", approved_at="2026-11-06T16:55:03Z"), view("a-2", approved_at="2026-11-06T16:55:03Z")]
        with self.assertRaisesRegex(live.LiveError, "a-1, a-2"):
            live.resolve_release(same, "sample", None)
        missing = [view("a-1", approved_at="2026-11-06T16:55:03Z"), view("a-2", approved_at="not a time")]
        with self.assertRaises(live.LiveError):
            live.resolve_release(missing, "sample", None)

    def test_releases_read_the_approval_time(self):
        kube = FakeKube({("agentreleases", None, "t"): {"items": [{"metadata": {"name": "r"}, "spec": {"agent": "sample", "approval": {"approved": True, "approvedAt": "2026-11-06T16:55:03Z"}}}]}})
        self.assertEqual(live.releases(kube, "t")[0].approved_at, "2026-11-06T16:55:03Z")

    def test_runner_pod_requires_exactly_one_ready_pod(self):
        def pod(name, ready=True, phase="Running"):
            return {"metadata": {"name": name, "uid": "uid-" + name}, "status": {"phase": phase, "containerStatuses": [{"name": "runner", "ready": ready, "containerID": "c", "imageID": "i", "restartCount": 0}]}}

        kube = FakeKube({("pods", None, "agent-platform"): {"items": [pod("a"), pod("b", ready=False)]}})
        self.assertEqual(live.runner_pod(kube, "tenant-test")["name"], "a")
        kube = FakeKube({("pods", None, "agent-platform"): {"items": [pod("a"), pod("b")]}})
        with self.assertRaises(live.LiveError):
            live.runner_pod(kube, "tenant-test")

    def test_format_listing_marks_ambiguous_and_none(self):
        rows = [
            {"agent": "a", "identity": "agent", "live": True, "ready": True, "releases": 2, "readyReleases": ["a-1", "a-2"], "runnable": None},
            {"agent": "b", "identity": None, "live": False, "ready": False, "releases": 0, "readyReleases": [], "runnable": None},
        ]
        text = live.format_listing(rows)
        self.assertIn("ambiguous (2 Ready; pass --release)", text)
        self.assertIn("absent", text)
        self.assertIn("none", text)


class BytesKube(FakeKube):
    """A FakeKube whose next exec answers with the given bytes as they are, for an answer that is not a JSON document."""

    def exec(self, pod, namespace, container, argv, stdin, timeout):
        if not (self.exec_results and isinstance(self.exec_results[0], bytes)):
            return super().exec(pod, namespace, container, argv, stdin, timeout)
        self.argvs.append(list(argv))
        self.stdins.append(stdin)
        self.exec_calls.append(json.loads(stdin[int(argv[-1]) :]))
        return subprocess.CompletedProcess(argv, 0, stdout=self.exec_results.pop(0), stderr=b"")


def kube_for_run(exec_results, identity_mode="agent", delegation_required=False, kube_class=FakeKube):
    pod = {"metadata": {"name": "runner-1", "uid": "uid-1"}, "status": {"phase": "Running", "containerStatuses": [{"name": "runner", "ready": True, "containerID": "c", "imageID": "i", "restartCount": 0}]}}
    release = {"metadata": {"name": RELEASE}, "spec": {"agent": "sample", "approval": {"approved": True}}, "status": {"ready": True, "signatureVerified": True, "policyDrift": False, "identityMode": identity_mode, "delegationRequired": delegation_required, "conditions": [{"type": "Ready", "status": "True", "reason": "Ready"}]}}
    return kube_class({("agentreleases", None, "tenant-test"): {"items": [release]}, ("pods", None, "agent-platform"): {"items": [pod]}, ("agents", None, "tenant-test"): {"items": []}}, exec_results)


class RunTests(unittest.TestCase):
    def plan(self, root, mode, required, grant):
        return run.plan(root, kube_for_run([], mode, required), "sample", release=None, grant_handle=grant, task={"request": "x"})

    def test_own_identity_agent_runs_without_a_grant_and_refuses_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            p = self.plan(root, "agent", False, None)
            self.assertEqual((p["release"], p["identity"], p["delegated"]), (RELEASE, "agent", False))
            with self.assertRaisesRegex(run.RunError, "takes no grant handle"):
                self.plan(root, "agent", False, "h")

    def test_optional_delegation_runs_as_the_agent_unless_a_grant_is_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            p = self.plan(root, "on-behalf-of", False, None)
            self.assertEqual((p["identity"], p["delegated"]), ("on-behalf-of", False))
            p = self.plan(root, "on-behalf-of", False, "h")
            self.assertEqual((p["identity"], p["delegated"]), ("on-behalf-of", True))

    def test_required_delegation_plans_consent_unless_a_grant_is_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            p = self.plan(root, "on-behalf-of", True, None)
            self.assertEqual((p["identity"], p["delegated"], p["consent"]), ("on-behalf-of", True, True))
            p = self.plan(root, "on-behalf-of", True, "h")
            self.assertEqual((p["identity"], p["delegated"], p["consent"]), ("on-behalf-of", True, False))
            # Consent is asked for in that one case only.
            for mode, required, grant in (("agent", False, None), ("on-behalf-of", False, None), ("on-behalf-of", False, "h")):
                self.assertIs(self.plan(root, mode, required, grant)["consent"], False, (mode, required, grant))

    def test_empty_grant_handle_is_refused_for_every_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            for mode, required in (("agent", False), ("on-behalf-of", False), ("on-behalf-of", True)):
                for empty in ("", " ", "\t\n"):
                    with self.assertRaisesRegex(run.RunError, "--grant-handle was given an empty value"):
                        self.plan(root, mode, required, empty)
            out = Path(tmp) / "run"
            with self.assertRaisesRegex(run.RunError, "empty value"):
                run.submit(root, "sample", {"request": "go"}, grant_handle="", out=out, kube=kube_for_run([], "on-behalf-of", False))
            self.assertFalse(out.exists())

    def test_submitted_grant_handle_reaches_the_runner_and_the_receipt_says_so(self):
        accepted = {"workflow_id": "w", "run_id": "r", "namespace": "agents-tenant-test", "task_queue": "sessions-tenant-test"}
        for required in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_root(Path(tmp))
                kube = kube_for_run([accepted], "on-behalf-of", required)
                out = Path(tmp) / "run"
                run.submit(root, "sample", {"request": "go"}, grant_handle="h-1", wait=False, out=out, kube=kube)
                receipt = json.loads((out / "receipt.json").read_text())
                self.assertEqual((receipt["identity"], receipt["delegated"]), ("on-behalf-of", True))
                self.assertEqual(kube.exec_calls[0]["grant_handle"], "h-1")
                for name in ("request.json", "receipt.json"):
                    self.assertNotIn("h-1", (out / name).read_text())

    def test_unreported_delegation_requirement_is_not_treated_as_optional(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            for unreported in (None, "false", 0, ""):
                with self.assertRaisesRegex(run.RunError, "does not report whether delegation is required"):
                    self.plan(root, "on-behalf-of", unreported, None)
            # The mode read from the Agent when the release reports none says nothing about the requirement.
            kube = kube_for_run([], None, None)
            kube.objects[("agents", None, "tenant-test")] = {"items": [{"metadata": {"name": "sample"}, "spec": {"identity": {"mode": "on-behalf-of", "onBehalfOf": {"required": False, "fallback": "agent"}}}}]}
            with self.assertRaisesRegex(run.RunError, "does not report whether delegation is required"):
                run.plan(root, kube, "sample", release=None, grant_handle=None, task={"request": "x"})

    def test_plan_refuses_an_oversized_task_and_an_unknown_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            with self.assertRaisesRegex(run.RunError, "16 KiB"):
                run.plan(root, kube_for_run([]), "sample", release=None, grant_handle=None, task={"request": "x" * 20000})
            with self.assertRaisesRegex(run.RunError, "identity mode is not reported"):
                self.plan(root, "someone-else", False, None)

    def test_submit_waits_and_writes_private_report(self):
        accepted = {"workflow_id": "session:tenant-test:sample:s", "run_id": "r", "namespace": "agents-tenant-test", "task_queue": "sessions-tenant-test"}
        running = {"workflow_id": "w", "run_id": "r", "status": "RUNNING", "query": {"state": "RUNNING"}}
        done = {"workflow_id": "w", "run_id": "r", "status": "COMPLETED", "query": {"state": "CLEANED"}, "result": {"outcome": "COMPLETED"}, "confirmed": True}
        report = dict(done, report="# Report\n", workspace=["workspace/report.md"])
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            kube = kube_for_run([accepted, running, done, report])
            out = Path(tmp) / "run"
            code, envelope = run.submit(root, "sample", {"request": "go"}, out=out, kube=kube, sleep=lambda s: None, clock=iter(range(0, 1000, 1)).__next__)
            self.assertEqual(code, 0)
            self.assertEqual(envelope["cleanup"], "CONFIRMED")
            self.assertEqual((out / "report.md").read_text(), "# Report\n")
            self.assertEqual(oct(os.stat(out / "report.md").st_mode & 0o777), "0o600")
            receipt = json.loads((out / "receipt.json").read_text())
            self.assertEqual(receipt["release"], RELEASE)
            self.assertEqual((receipt["identity"], receipt["delegated"]), ("agent", False))
            self.assertNotIn("grant_handle", (out / "request.json").read_text())
            self.assertEqual([c["action"] for c in kube.exec_calls], ["submit", "status", "status", "report"])
            self.assertEqual(kube.exec_calls[0]["grant_handle"], None)

    def test_submit_reports_timeout_and_unconfirmed_completion(self):
        accepted = {"workflow_id": "w", "run_id": "r", "namespace": "agents-tenant-test", "task_queue": "sessions-tenant-test"}
        running = {"workflow_id": "w", "run_id": "r", "status": "RUNNING", "query": {}}
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            clock = iter([0, 1000, 1000, 1000]).__next__
            code, envelope = run.submit(root, "sample", {"request": "go"}, out=Path(tmp) / "a", kube=kube_for_run([accepted, running]), wait_timeout=5, sleep=lambda s: None, clock=clock)
            self.assertEqual((code, envelope.kind), (124, "not-confirmed"))
            self.assertEqual(envelope["cleanup"], "NOT_CONFIRMED")
            self.assertEqual(envelope["next"], f"just agent status --receipt {Path(tmp) / 'a' / 'receipt.json'}")
            failed = {"workflow_id": "w", "run_id": "r", "status": "COMPLETED", "query": {"state": "FAILED"}, "result": {"outcome": "FAILED"}, "confirmed": False}
            kube = kube_for_run([accepted, failed])
            code, envelope = run.submit(root, "sample", {"request": "go"}, out=Path(tmp) / "b", kube=kube, sleep=lambda s: None)
            self.assertEqual(code, 1)
            self.assertFalse((Path(tmp) / "b/report.md").exists())
            self.assertEqual([c["action"] for c in kube.exec_calls], ["submit", "status"])

    def test_remote_error_is_surfaced_without_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            out = Path(tmp) / "a"
            code, envelope = run.submit(root, "sample", {"request": "go"}, out=out, kube=kube_for_run([{"error": "session identity already exists"}]))
            # An own-identity run has no grant to speak of; the remote answer is passed on as it came.
            self.assertEqual((code, envelope["status"], envelope["reason"]), (2, "SUBMIT_UNCONFIRMED", "remote submit failed: session identity already exists"))
            self.assertEqual(envelope.kind, "refused")
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["request.json", "status.json"])
            self.assertEqual(json.loads((out / "status.json").read_text()), envelope)


class StateTests(unittest.TestCase):
    def test_snapshot_summarizes_flux_pods_agents_and_releases(self):
        def kustomization(name, ready=True):
            return {"metadata": {"name": name}, "spec": {}, "status": {"lastAppliedRevision": "main@sha1:abc", "conditions": [{"type": "Ready", "status": "True" if ready else "False", "message": "" if ready else "boom"}]}}

        def pod(name, ready=True, phase="Running"):
            return {"metadata": {"name": name}, "status": {"phase": phase, "containerStatuses": [{"name": "c", "ready": ready}]}}

        release = {"metadata": {"name": RELEASE}, "spec": {"agent": "sample", "approval": {"approved": True}}, "status": {"ready": False, "signatureVerified": True, "policyDrift": True, "conditions": [{"type": "Ready", "status": "False", "reason": "PolicyDrift"}]}}
        agent = {"metadata": {"name": "sample"}, "spec": {"identity": {"mode": "agent"}}, "status": {"conditions": [{"type": "Ready", "status": "False"}]}}
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            kube = FakeKube({
                ("kustomizations.kustomize.toolkit.fluxcd.io", None, "flux-system"): {"items": [kustomization("apps"), kustomization("keycloak", ready=False)]},
                ("pods", None, "agent-platform"): {"items": [pod("aps"), pod("runner", ready=False), pod("job", phase="Succeeded")]},
                ("pods", None, "tenant-test"): {"items": [pod("s-abc-g1")]},
                ("agents", None, "tenant-test"): {"items": [agent]},
                ("agentreleases", None, "tenant-test"): {"items": [release]},
            })
            snap = state.snapshot(root, kube, prs=False)
        self.assertEqual([k["name"] for k in snap["flux"] if not k["ready"]], ["keycloak"])
        self.assertEqual(snap["platformPods"], {"total": 3, "unhealthy": [{"name": "runner", "phase": "Running", "ready": False}]})
        tenant = snap["tenants"]["tenant-test"]
        self.assertEqual(tenant["agents"]["notReady"], ["sample"])
        self.assertEqual(tenant["releases"]["approvedNotReady"], [f"{RELEASE} (PolicyDrift)"])
        self.assertEqual(tenant["sandboxPods"], ["s-abc-g1"])
        text = state.format_snapshot(snap)
        self.assertIn("NOT READY", text)
        self.assertIn("boom", text)
        self.assertIn("(gh unavailable)", text)


class RemoteScriptTests(unittest.TestCase):
    def test_remote_script_compiles_and_stays_within_its_imports(self):
        path = OPS / "agent_ops/remote_session.py"
        py_compile.compile(str(path), doraise=True)
        tree = ast.parse(path.read_text())
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                modules.add((node.module or "").split(".")[0])
        self.assertTrue(modules <= {"asyncio", "dataclasses", "hashlib", "io", "json", "os", "re", "ssl", "sys", "tarfile", "urllib", "uuid", "datetime", "temporalio", "runner"}, modules)
        text = path.read_text()
        for forbidden in ("token.json", "state.json", "PAYLOAD_KEY_FILE", "TEMPORAL_TLS", "open(\"/etc"):
            self.assertNotIn(forbidden, text)
        self.assertIn('"workspace/report.md"', text)


def synced_root(tmp: Path) -> Path:
    """A root whose sample Agent carries a header from REPO, as a registered agent does, with the files the feed renderer reads."""
    root = make_root(tmp, release_text=None)
    signers = (root / layout.SIGNERS).read_bytes()
    build_tree(root)  # the feed's inputs, which also writes an empty signer ConfigMap
    (root / layout.SIGNERS).write_bytes(signers)
    file = root / layout.AGENTS_DIR / "tenant-test/sample/agent.yaml"
    file.write_text(sync.header(REPO, "sample", "a" * 40, AGENT_BODY) + AGENT_BODY)
    return root


class RegisterTests(unittest.TestCase):
    def test_single_repository_pin_is_the_agentctl_shape(self):
        self.assertEqual(register.subject_regexp({REPO: ("sample", "other")}), PIN)
        self.assertEqual(register.subject_regexp({REPO: ("other", "sample", "sample")}), PIN)
        any_agent = register.subject_regexp({REPO: ()})
        self.assertIn("@refs/tags/[a-z0-9-]+/v[0-9]", any_agent)
        with self.assertRaises(register.RegisterError):
            register.subject_regexp({})
        with self.assertRaises(register.RegisterError):
            register.subject_regexp({"not a repo": ("a",)})
        with self.assertRaises(register.RegisterError):  # a wildcard repository beside others
            register.subject_regexp({REPO: ("sample",), "example/other": ()})

    def test_several_repositories_each_bound_to_their_agents(self):
        pin = register.subject_regexp({REPO: ("sample",), "example/my-agent": ("my-agent",)})
        self.assertTrue(pin.startswith("^https://github\\.com/(?:") and pin.endswith("$"))
        ok = lambda repo, agent: layout.subject_matches({"subjectRegExp": pin}, layout.expected_subject(repo, f"{agent}/v1.0.0"))  # noqa: E731
        self.assertTrue(ok(REPO, "sample") and ok("example/my-agent", "my-agent"))
        self.assertFalse(ok(REPO, "my-agent") or ok("example/my-agent", "sample"))
        self.assertFalse(layout.subject_matches({"subjectRegExp": pin}, layout.expected_subject(REPO, "sample/v1").replace("refs/tags", "refs/heads")))

    def test_committed_tenant_test_pin_is_derived_from_the_sync_headers(self):
        """The real repository: both pin copies equal the pin derived from the headers of every committed Agent."""
        result = register.check(ROOT)
        self.assertTrue(result["ok"], result)
        row = next(r for r in result["tenants"] if r["tenant"] == "tenant-test")
        self.assertEqual(list(row["sources"]), ["X-McKay/zetra-agents"])
        committed = sorted(p.parent.name for p in (ROOT / layout.AGENTS_DIR / "tenant-test").glob("*/agent.yaml"))
        self.assertTrue(committed)
        self.assertEqual(sorted(row["sources"]["X-McKay/zetra-agents"]), committed)  # no committed Agent is missing from the pin, and the pin names none that is not committed
        self.assertEqual(register.derived_pin(ROOT, "tenant-test"), register.committed_pins(ROOT, "tenant-test")["configmap"])

    def test_check_reports_drift_in_either_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            # The fixture pin also admits `other`, which has no committed Agent: drift until regenerated.
            result = register.check(root)
            self.assertEqual(result["tenants"][0]["state"], "drift")
            changed = register.write_pins(root, "tenant-test", register.derived_pin(root, "tenant-test"))
            self.assertEqual(len(changed), 2)
            self.assertTrue(register.check(root)["ok"])
            ns = root / register.NAMESPACES
            ns.write_text(ns.read_text().replace("(?:sample)", "(?:sample|evil)"))
            row = register.check(root)["tenants"][0]
            self.assertEqual(row["state"], "drift")
            self.assertIn("namespace", row["detail"])
            # Comments and the other Namespace survive a rewrite.
            text = ns.read_text()
            self.assertIn("# the pin, as the real file carries it", text)
            self.assertIn("name: agent-platform", text)
            self.assertIn("# yamllint disable-line rule:line-length", text)

    def test_register_adds_the_agent_and_regenerates_both_pins(self):
        new_body = AGENT_BODY.replace("name: sample", "name: new-agent").replace("Sample", "New")
        git = FakeGit({"b" * 40: {"agents/new-agent/deploy/agent.yaml": new_body}}, "b" * 40)
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            with patch.object(sync, "_git", git):
                result = register.register(root, "tenant-test", "example/my-agent", ["new-agent"], Path("/src"))
            self.assertEqual(result["added"], ["new-agent"])
            self.assertEqual(result["sources"], {REPO: ["sample"], "example/my-agent": ["new-agent"]})
            self.assertEqual(len(result["pinFiles"]), 2)
            self.assertEqual(
                result["files"],
                sorted(
                    [
                        str(layout.AGENTS_DIR / "kustomization.yaml"),
                        str(layout.AGENTS_DIR / "tenant-test/new-agent/agent.yaml"),
                        str(layout.AGENTS_DIR / "tenant-test/new-agent/kustomization.yaml"),
                        str(layout.SIGNERS),
                        str(register.NAMESPACES),
                        str(registry_feed.FEED),
                    ]
                ),
            )
            # The feed is rendered by `register` itself: it already names the new repository and agent.
            self.assertEqual((root / registry_feed.FEED).read_bytes(), registry_feed.feed_bytes(registry_feed.render(root)))
            self.assertEqual({t["repository"]: t["agents"] for t in registry_feed.render(root)["trustedRepositories"]}, {REPO: ["sample"], "example/my-agent": ["new-agent"]})
            d = layout.find_agent(root, "new-agent")
            meta, body = sync.split(d.agent_file.read_text())
            self.assertEqual((meta["repo"], body), ("example/my-agent", new_body))
            self.assertEqual(layout.kustomization_resources(d), ["agent.yaml"])
            top = yaml.safe_load((root / layout.AGENTS_DIR / "kustomization.yaml").read_text())
            self.assertEqual(top["resources"], ["tenant-test/sample/", "tenant-test/new-agent/"])
            self.assertTrue(register.check(root)["ok"])
            pin = layout.signer_pin(root, "tenant-test")
            self.assertTrue(layout.subject_matches(pin, layout.expected_subject("example/my-agent", "new-agent/v0.1.0")))
            self.assertFalse(layout.subject_matches(pin, layout.expected_subject("example/my-agent", "sample/v0.1.0")))
            self.assertFalse(layout.subject_matches(pin, layout.expected_subject(REPO, "new-agent/v0.1.0")))
            self.assertTrue(sync.check(root)["ok"])
            # Registering again is idempotent for the same repository and refused for another.
            with patch.object(sync, "_git", git):
                again = register.register(root, "tenant-test", "example/my-agent", ["new-agent"], Path("/src"))
            self.assertEqual((again["added"], again["alreadyRegistered"], again["pinFiles"], again["files"]), ([], ["new-agent"], [], []))
            with patch.object(sync, "_git", git), self.assertRaises(register.RegisterError):
                register.register(root, "tenant-test", "example/other", ["new-agent"], Path("/src"))
            with patch.object(sync, "_git", git), self.assertRaises((register.RegisterError, layout.LayoutError)):
                register.register(root, "tenant-other", "example/other", ["x"], Path("/src"))  # no such tenant pin

    def test_register_rolls_everything_back_when_the_feed_cannot_be_rendered(self):
        new_body = AGENT_BODY.replace("name: sample", "name: new-agent")
        git = FakeGit({"b" * 40: {"agents/new-agent/deploy/agent.yaml": new_body}}, "b" * 40)
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            watched = [root / layout.AGENTS_DIR / "kustomization.yaml", root / layout.SIGNERS, root / register.NAMESPACES, root / registry_feed.FEED]
            watched[3].parent.mkdir(parents=True, exist_ok=True)
            watched[3].write_bytes(registry_feed.feed_bytes(registry_feed.render(root)))
            before = [p.read_bytes() for p in watched]
            (root / registry_feed.CATALOG).write_text("version: 2\n")  # the renderer refuses this catalog
            with patch.object(sync, "_git", git), self.assertRaisesRegex(register.RegisterError, "feed could not be rendered") as caught:
                register.register(root, "tenant-test", "example/my-agent", ["new-agent"], Path("/src"))
            self.assertEqual(caught.exception.code, "validation-failed")
            self.assertEqual([p.read_bytes() for p in watched], before)
            self.assertFalse((root / layout.AGENTS_DIR / "tenant-test/new-agent").exists())

    def test_register_leaves_nothing_behind_when_the_source_refuses(self):
        cases = {
            "no such agent": FakeGit({"b" * 40: {}}, "b" * 40),
            "invalid yaml": FakeGit({"b" * 40: {"agents/ghost/deploy/agent.yaml": "kind: [unclosed\n"}}, "b" * 40),
            "wrong identity": FakeGit({"b" * 40: {"agents/ghost/deploy/agent.yaml": AGENT_BODY}}, "b" * 40),
        }
        for label, git in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                root = synced_root(Path(tmp))
                with patch.object(sync, "_git", git), self.assertRaises(sync.SyncError):
                    register.register(root, "tenant-test", "example/my-agent", ["ghost"], Path("/src"))
                self.assertFalse((root / layout.AGENTS_DIR / "tenant-test/ghost").exists())
                self.assertEqual([d.agent for d in layout.agent_dirs(root)], ["sample"])
                top = yaml.safe_load((root / layout.AGENTS_DIR / "kustomization.yaml").read_text())
                self.assertEqual(top["resources"], ["tenant-test/sample/"])

    def test_register_repairs_a_missing_listing_and_refuses_an_unappendable_kustomization(self):
        new_body = AGENT_BODY.replace("name: sample", "name: new-agent")
        git = FakeGit({"b" * 40: {"agents/new-agent/deploy/agent.yaml": new_body}}, "b" * 40)
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            top = root / layout.AGENTS_DIR / "kustomization.yaml"
            original = top.read_text()
            top.write_text(original + "commonLabels: {}\n")
            with patch.object(sync, "_git", git), self.assertRaises(layout.LayoutError):
                register.register(root, "tenant-test", "example/my-agent", ["new-agent"], Path("/src"))
            self.assertFalse((root / layout.AGENTS_DIR / "tenant-test/new-agent").exists())
            top.write_text(original)
            with patch.object(sync, "_git", git):
                register.register(root, "tenant-test", "example/my-agent", ["new-agent"], Path("/src"))
            # Simulate a run that stopped between the sync and the listing.
            top.write_text(original)
            with patch.object(sync, "_git", git):
                again = register.register(root, "tenant-test", "example/my-agent", ["new-agent"], Path("/src"))
            self.assertEqual(again["alreadyRegistered"], ["new-agent"])
            self.assertEqual(yaml.safe_load(top.read_text())["resources"], ["tenant-test/sample/", "tenant-test/new-agent/"])

    def test_write_pins_changes_neither_file_when_one_cannot_be_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            ns = root / register.NAMESPACES
            before = ((root / layout.SIGNERS).read_text(), ns.read_text())
            ns.write_text(ns.read_text().replace("agentplatform.io/signer-subject-regexp:", "other-annotation:"))
            with self.assertRaises(register.RegisterError):
                register.write_pins(root, "tenant-test", register.derived_pin(root, "tenant-test"))
            self.assertEqual((root / layout.SIGNERS).read_text(), before[0])
            with self.assertRaises(register.RegisterError):
                register.write_pins(root, "tenant-test", "^x'y$")

    def test_names_must_match_fully_and_sync_refuses_a_silent_repository_move(self):
        self.assertIsNone(layout.NAME.match("sample\n"))
        self.assertIsNone(layout.TAG.match("sample/v1.0.0\n"))
        with self.assertRaises(register.RegisterError):
            register.subject_regexp({"o/r\n": ("sample",)})
        with self.assertRaises(register.RegisterError):
            register.subject_regexp({"o/r": ("sample\n",)})
        git = FakeGit({"a" * 40: {"agents/sample/deploy/agent.yaml": AGENT_BODY}}, "a" * 40)
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            with patch.object(sync, "_git", git), self.assertRaises(sync.SyncError):
                sync.sync(root, "sample", Path("/src"), repo="example/other")
            self.assertEqual(sync.source_repo(layout.find_agent(root, "sample")), REPO)
            with patch.object(sync, "_git", git):
                sync.sync(root, "sample", Path("/src"), repo="example/other", allow_repo_change=True)
            self.assertEqual(sync.source_repo(layout.find_agent(root, "sample")), "example/other")

    def test_check_flags_pins_without_agents_and_duplicate_agent_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            register.write_pins(root, "tenant-test", register.derived_pin(root, "tenant-test"))
            self.assertTrue(register.check(root)["ok"])
            signers = root / layout.SIGNERS
            signers.write_text(signers.read_text() + "  tenant-stale: |\n    {\"issuer\": \"x\", \"subjectRegExp\": \"^a$\", \"vulnExceptions\": []}\n")
            result = register.check(root)
            self.assertFalse(result["ok"])
            self.assertIn("no committed Agents", [r for r in result["tenants"] if r["tenant"] == "tenant-stale"][0]["detail"])
            other = root / layout.AGENTS_DIR / "tenant-two/sample/agent.yaml"
            other.parent.mkdir(parents=True)
            other.write_text(sync.header(REPO, "sample", "a" * 40, AGENT_BODY.replace("tenant-test", "tenant-two")) + AGENT_BODY.replace("tenant-test", "tenant-two"))
            result = register.check(root)
            self.assertTrue(any("more than one tenant" in r["detail"] for r in result["tenants"]))


class StageSourceTests(unittest.TestCase):
    def test_lock_is_the_repository_lock_with_a_per_agent_fallback(self):
        lock = "locked\n"
        manifest = "manifest\n"
        release = yaml.safe_load(RELEASE_TEXT)
        release["spec"]["lockSha256"] = hashlib.sha256(lock.encode()).hexdigest()
        release["spec"]["manifestSha256"] = hashlib.sha256(manifest.encode()).hexdigest()
        text = yaml.safe_dump(release, sort_keys=False)
        predicate = json.dumps({"release": RELEASE, "buildRevision": "c" * 40, "lockSha256": release["spec"]["lockSha256"], "manifestSha256": release["spec"]["manifestSha256"], "policySha256": "22" * 32})

        def staged(root, files):
            def fake_download(repo, tag, dest):
                assets(dest, **{"agentrelease.yaml": text, "predicate.json": predicate})

            with patch.object(stage, "download", fake_download), patch.object(sync, "_git", FakeGit({"c" * 40: files}, "c" * 40)):
                return stage.stage(root, "sample", TAG, source=Path("/src"))

        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))  # the repository comes from the header, no --repo
            result = staged(root, {"agents/sample/agent.yaml": manifest, "uv.lock": lock})
            self.assertEqual((result["lock"], result["sourceHashes"]), ("uv.lock", "verified"))
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            result = staged(root, {"agents/sample/agent.yaml": manifest, "agents/sample/uv.lock": lock})
            self.assertEqual(result["lock"], "agents/sample/uv.lock")
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            with self.assertRaises(stage.StageError):
                staged(root, {"agents/sample/agent.yaml": manifest, "uv.lock": "other\n"})


def completed_failure(stderr, code=1):
    return subprocess.CalledProcessError(code, ["x"], stderr=stderr)


class FailureCauseTests(unittest.TestCase):
    def raised(self, exc, call):
        with patch("subprocess.run", side_effect=exc):
            try:
                call()
            except Exception as caught:  # noqa: BLE001
                return str(caught)
        self.fail("nothing raised")

    def test_kubectl_get_names_each_cause(self):
        get = lambda: live.Kube("/k").get("pods", None, "ns")  # noqa: E731
        self.assertIn("not installed", self.raised(FileNotFoundError(2, "no"), get))
        self.assertIn("timed out after 30 seconds", self.raised(subprocess.TimeoutExpired(["kubectl"], 30), get))
        denied = 'Error from server (Forbidden): pods is forbidden: User "x" cannot list resource "pods"'
        text = self.raised(completed_failure("noise\n" + denied + "\n\n"), get)
        self.assertIn("kubectl exited 1", text)
        self.assertTrue(text.endswith(denied), text)
        long = self.raised(completed_failure("e" * 1000), get)
        self.assertLess(len(long), 300)
        self.assertIn("kubectl exited 1", self.raised(completed_failure(""), get))

    def test_gh_download_failure_names_the_cause_and_hints_at_auth(self):
        call = lambda: stage.download("o/r", "t", Path("/nonexistent"))  # noqa: E731
        self.assertIn("gh is not installed", self.raised(FileNotFoundError(2, "no"), call))
        self.assertIn("timed out after 120 seconds", self.raised(subprocess.TimeoutExpired(["gh"], 120), call))
        text = self.raised(completed_failure("first\nHTTP 404: Not Found"), call)
        self.assertIn("HTTP 404: Not Found", text)
        self.assertNotIn("first", text)
        self.assertIn("gh auth status", text)

    def test_source_checkout_failure_carries_the_last_stderr_line(self):
        call = lambda: sync._git(Path("/src"), "rev-parse", "HEAD")  # noqa: E731
        text = self.raised(completed_failure("fatal: detected dubious ownership", 128), call)
        self.assertIn("exited 128: fatal: detected dubious ownership", text)
        self.assertIn("not installed", self.raised(FileNotFoundError(2, "no"), call))
        self.assertIn("timed out", self.raised(subprocess.TimeoutExpired(["git"], 30), call))


class CheckSyncNamesTests(unittest.TestCase):
    def test_unknown_agent_is_refused_naming_the_valid_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            with self.assertRaisesRegex(sync.SyncError, "nosuch.*committed agents are: sample"):
                sync.check(root, agents=["nosuch"])
            with self.assertRaises(sync.SyncError):
                sync.check(root, agents=["sample", "nosuch"])
            self.assertEqual(sync.check(root, agents=["sample"])["agents"][0]["agent"], "sample")
            with patch("sys.stderr"):
                self.assertEqual(cli.main(["--root", str(root), "check-sync", "nosuch"]), 2)


class CliFlagTests(unittest.TestCase):
    def parse(self, *argv):
        with patch("sys.stderr"), patch.object(run, "submit", side_effect=SystemExit(99)):
            try:
                return cli.main(["run", "sample", "--task", "x", *argv])
            except SystemExit as exc:
                return exc.code

    def test_numeric_flags_must_be_positive(self):
        for flag in ("--poll-interval", "--wait-timeout", "--max-boundaries"):
            for bad in ("0", "-1", "abc"):
                self.assertEqual(self.parse(flag, bad), 2, (flag, bad))
        for bad in ("nan", "inf"):
            self.assertEqual(self.parse("--poll-interval", bad), 2)
        self.assertEqual(self.parse("--max-boundaries", "1.5"), 2)
        self.assertEqual(self.parse("--poll-interval", "0.5", "--wait-timeout", "1", "--max-boundaries", "3"), 99)  # got as far as submit

    def test_status_and_cancel_take_no_wait_flags(self):
        for command in ("status", "cancel"):
            for flag in ("--wait-timeout", "--poll-interval"):
                with patch("sys.stderr"), self.assertRaises(SystemExit) as caught:
                    cli.main([command, "--receipt", "r.json", flag, "5"])
                self.assertEqual(caught.exception.code, 2)
        with patch("sys.stderr"), patch.object(run, "resume", side_effect=SystemExit(99)), self.assertRaises(SystemExit) as caught:
            cli.main(["wait", "--receipt", "r.json", "--wait-timeout", "5", "--poll-interval", "1"])
        self.assertEqual(caught.exception.code, 99)

    def test_every_flag_and_positional_has_help(self):
        holder = {}

        def capture(self, *a, **k):
            holder["p"] = self
            raise SystemExit(0)

        with patch.object(argparse.ArgumentParser, "parse_args", capture), self.assertRaises(SystemExit):
            cli.main([])
        subs = next(a for a in holder["p"]._actions if isinstance(a, argparse._SubParsersAction))
        missing = [(name, action.dest) for name, sp in subs.choices.items() for action in sp._actions if not action.help]
        self.assertEqual(missing, [])


class ReleaseChoiceTests(unittest.TestCase):
    ACCEPTED = {"workflow_id": "w", "run_id": "r", "namespace": "agents-tenant-test", "task_queue": "sessions-tenant-test"}

    def kube(self, exec_results):
        pod = {"metadata": {"name": "runner-1", "uid": "uid-1"}, "status": {"phase": "Running", "containerStatuses": [{"name": "runner", "ready": True, "containerID": "c", "imageID": "i", "restartCount": 0}]}}

        def release(name, when):
            return {"metadata": {"name": name}, "spec": {"agent": "sample", "approval": {"approved": True, "approvedAt": when}}, "status": {"ready": True, "signatureVerified": True, "policyDrift": False, "identityMode": "agent", "delegationRequired": False}}

        items = [release("sample-old", "2026-11-06T16:55:03Z"), release("sample-new", "2026-11-09T00:11:27Z")]
        return FakeKube({("agentreleases", None, "tenant-test"): {"items": items}, ("pods", None, "agent-platform"): {"items": [pod]}, ("agents", None, "tenant-test"): {"items": []}}, exec_results)

    def test_default_run_uses_the_newest_and_records_the_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            out = Path(tmp) / "a"
            code, envelope = run.submit(root, "sample", {"request": "go"}, wait=False, out=out, kube=self.kube([self.ACCEPTED]))
            self.assertEqual(code, 0)
            self.assertEqual((envelope["receipt"]["release"], envelope["receipt"]["releaseChoice"]), ("sample-new", "default"))
            self.assertEqual(json.loads((out / "receipt.json").read_text())["releaseChoice"], "default")

    def test_pinned_run_records_an_explicit_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            out = Path(tmp) / "a"
            code, envelope = run.submit(root, "sample", {"request": "go"}, release="sample-old", wait=False, out=out, kube=self.kube([self.ACCEPTED]))
            self.assertEqual((envelope["receipt"]["release"], envelope["receipt"]["releaseChoice"]), ("sample-old", "explicit"))
            self.assertEqual(json.loads((out / "receipt.json").read_text())["releaseChoice"], "explicit")

    def test_listing_shows_the_release_run_would_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            row = live.listing(root, self.kube([]))[0]
            self.assertEqual(row["runnable"], "sample-new")
            self.assertEqual(row["readyReleases"], ["sample-new", "sample-old"])

    def receipt(self, tmp):
        root = make_root(Path(tmp))
        out = Path(tmp) / "a"
        run.submit(root, "sample", {"request": "go"}, release="sample-old", wait=False, out=out, kube=self.kube([self.ACCEPTED]))
        return out / "receipt.json"

    def test_a_receipt_without_the_choice_still_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.receipt(tmp)
            receipt = json.loads(path.read_text())
            del receipt["releaseChoice"]
            path.write_text(json.dumps(receipt))
            code, envelope = run.resume(path, "status", kube=self.kube([{"workflow_id": "w", "run_id": "r", "status": "RUNNING", "query": {}}]))
            self.assertEqual((code, envelope["status"], getattr(envelope, "kind", None)), (0, "RUNNING", None))

    def status_through_main(self, answers):
        """`status` run through the command entry point, with the real `resume` and a fake runner answering `answers`."""
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as tmp:
            path = self.receipt(tmp)
            out = io.StringIO()
            with patch.object(live, "Kube", lambda: self.kube(answers)), contextlib.redirect_stdout(out):
                code = cli.main(["--root", tmp, "status", "--receipt", str(path)])
            return code, json.loads(out.getvalue())

    def test_status_of_a_running_session_succeeds_through_main(self):
        code, document = self.status_through_main([{"workflow_id": "w", "run_id": "r", "status": "RUNNING", "query": {"state": "RUNNING"}}])
        self.assertEqual((code, document["ok"], document["status"], document["cleanup"]), (0, True, "RUNNING", "NOT_CONFIRMED"))
        self.assertNotIn("error", document)
        self.assertEqual({"receipt", "status", "query", "cleanup", "ok"}, set(document))

    def test_status_of_a_closed_session_keeps_its_exit_code_through_main(self):
        base = {"workflow_id": "w", "run_id": "r", "query": {"state": "CLEANED"}}
        code, document = self.status_through_main([dict(base, status="COMPLETED", confirmed=True), dict(base, status="COMPLETED", report="# R\n", workspace=[])])
        self.assertEqual((code, document["ok"], document["status"]), (0, True, "COMPLETED"))
        for status, confirmed in (("COMPLETED", False), ("FAILED", True), ("CANCELED", False), ("TIMED_OUT", False)):
            with self.subTest(status=status, confirmed=confirmed):
                code, document = self.status_through_main([dict(base, status=status, confirmed=confirmed)])
                self.assertEqual((code, document["ok"], document["error"]["code"]), (1, False, "failed"))

    def test_cancel_exits_zero_only_when_the_runner_accepted_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.receipt(tmp)
            code, envelope = run.resume(path, "cancel", kube=self.kube([{"workflow_id": "w", "run_id": "r", "cancel_requested": True}]))
            self.assertEqual((code, envelope["cancel"]["cancel_requested"]), (0, True))
            code, _ = run.resume(path, "cancel", kube=self.kube([{"workflow_id": "w", "run_id": "r", "cancel_requested": False}]))
            self.assertEqual(code, 1)
            code, _ = run.resume(path, "cancel", kube=self.kube([{"workflow_id": "w", "run_id": "r"}]))
            self.assertEqual(code, 1)


SWITCH_OFF = """patches:
  - patch: |-
      apiVersion: agentplatform.io/v1alpha1
      kind: Agent
      metadata:
        name: %s
        namespace: tenant-test
      spec:
        enabled: %s
"""


class RetiredAgentTests(unittest.TestCase):
    """An agent switched off by a patch in its own kustomization: its files stay, `ls` says so, and its source may go."""

    def switch_off(self, root: Path, name: str = "sample", value: str = "false") -> None:
        file = root / layout.AGENTS_DIR / "tenant-test/sample/kustomization.yaml"
        file.write_text(file.read_text() + SWITCH_OFF % (name, value))

    def test_switched_off_reads_only_a_patch_that_disables_this_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            d = layout.find_agent(root, "sample")
            self.assertFalse(layout.switched_off(d))
            self.switch_off(root, name="other")
            self.assertFalse(layout.switched_off(d))
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            self.switch_off(root, value="true")
            self.assertFalse(layout.switched_off(layout.find_agent(root, "sample")))
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            self.switch_off(root)
            self.assertTrue(layout.switched_off(layout.find_agent(root, "sample")))
            # The synced file is untouched: the patch is the only place that says so.
            self.assertNotIn("enabled", layout.committed_agent(layout.find_agent(root, "sample"))["spec"])

    def test_check_sync_accepts_removed_source_only_for_a_switched_off_agent(self):
        git = FakeGit({"a" * 40: {"agents/sample/deploy/agent.yaml": AGENT_BODY}, "b" * 40: {}}, "b" * 40)
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            with patch.object(sync, "_git", git):
                result = sync.check(root, source=Path("/src"))
            self.assertFalse(result["ok"])
            self.assertEqual(result["agents"][0]["state"], "fail")
            self.assertIn("no longer has agents/sample/deploy/agent.yaml", result["agents"][0]["detail"])
            self.switch_off(root)
            with patch.object(sync, "_git", git):
                result = sync.check(root, source=Path("/src"))
            self.assertTrue(result["ok"])
            row = result["agents"][0]
            self.assertEqual((row["state"], row["stale"], row["sourceHead"]), ("ok", False, "b" * 40))
            self.assertIn("switched off here", row["detail"])

    def test_check_sync_still_fails_a_switched_off_agent_whose_recorded_commit_is_gone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synced_root(Path(tmp))
            self.switch_off(root)
            with patch.object(sync, "_git", FakeGit({"b" * 40: {}}, "b" * 40)):
                row = sync.check(root, source=Path("/src"))["agents"][0]
            self.assertEqual(row["state"], "fail")

    def test_listing_says_the_agent_is_switched_off(self):
        def agent(enabled):
            spec = {"identity": {"mode": "agent"}, "capabilities": {}}
            if enabled is not None:
                spec["enabled"] = enabled
            return {"metadata": {"name": "sample"}, "spec": spec, "status": {"conditions": [{"type": "Ready", "status": "False" if enabled is False else "True"}]}}

        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            for enabled, expected in ((None, True), (True, True), (False, False)):
                kube = FakeKube({("agents", None, "tenant-test"): {"items": [agent(enabled)]}, ("agentreleases", None, "tenant-test"): {"items": []}})
                rows = live.listing(root, kube)
                self.assertIs(rows[0]["enabled"], expected)
            self.assertIn("none (the agent is switched off)", live.format_listing(rows))
            kube = FakeKube({("agents", None, "tenant-test"): {"items": []}, ("agentreleases", None, "tenant-test"): {"items": []}})
            self.assertIs(live.listing(root, kube)[0]["enabled"], True)  # not applied yet: nothing says it is off

    def test_the_retired_agents_of_this_repository_are_switched_off_and_nothing_else_is(self):
        off = sorted(d.agent for d in layout.agent_dirs(ROOT) if layout.switched_off(d))
        self.assertEqual(
            off,
            [
                "conformance",
                "conformance-b",
                "conformance-budget-day-retry",
                "conformance-budget-day-retry2",
                "conformance-checkpoint",
                "conformance-protocol",
                "skill-rehearsal",
            ],
        )


FIXTURE_LABEL = """patches:
  - patch: |-
      apiVersion: agentplatform.io/v1alpha1
      kind: Agent
      metadata:
        name: %s
        namespace: tenant-test
        labels:
          agentplatform.io/purpose: fixture
"""
# Every agent that exists to test the platform. An agent is meant for use unless a reviewed change adds it here and
# labels it in its own kustomization.
FIXTURES = [
    "alias-rehearsal-fail",
    "alias-rehearsal-pass",
    "conformance",
    "conformance-b",
    "conformance-budget-day",
    "conformance-budget-day-retry",
    "conformance-budget-day-retry2",
    "conformance-budget-session",
    "conformance-checkpoint",
    "conformance-lifecycle",
    "conformance-performance",
    "conformance-protocol",
    "conformance-transport",
    "skill-rehearsal",
]


class FixtureTests(unittest.TestCase):
    """A test fixture is labelled by a patch in its own kustomization; `ls` leaves fixtures out unless asked."""

    def label(self, root: Path, name: str = "sample") -> Path:
        """Put the label patch above `resources:`, where the real files carry it."""
        file = root / layout.AGENTS_DIR / "tenant-test/sample/kustomization.yaml"
        file.write_text(file.read_text().replace("resources:\n", FIXTURE_LABEL % name + "resources:\n"))
        return file

    def live_agent(self, labels=None, enabled=None, name="sample"):
        spec = {"identity": {"mode": "agent"}, "capabilities": {}}
        if enabled is not None:
            spec["enabled"] = enabled
        metadata = {"name": name} | ({"labels": labels} if labels is not None else {})
        return {"metadata": metadata, "spec": spec, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}

    def kube(self, *agents):
        return FakeKube({("agents", None, "tenant-test"): {"items": list(agents)}, ("agentreleases", None, "tenant-test"): {"items": []}})

    def test_purpose_reads_only_a_label_patched_onto_this_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            d = layout.find_agent(root, "sample")
            self.assertIsNone(layout.purpose(d))
            self.label(root, name="other")
            self.assertIsNone(layout.purpose(d))
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            file = self.label(root)
            d = layout.find_agent(root, "sample")
            self.assertEqual(layout.purpose(d), "fixture")
            self.assertFalse(layout.switched_off(d))
            # The synced file is untouched, and a release can still be staged: the list still ends the file.
            self.assertNotIn("labels", layout.committed_agent(d)["metadata"])
            layout.append_resource(d, "agentrelease-v9.yaml")
            self.assertTrue(file.read_text().endswith("  - agentrelease-v9.yaml\n"))
            self.assertEqual(layout.purpose(d), "fixture")

    def test_listing_takes_the_purpose_from_the_applied_label_or_else_from_the_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            self.assertIsNone(live.listing(root, self.kube(self.live_agent()))[0]["purpose"])
            self.assertIsNone(live.listing(root, self.kube(self.live_agent(labels={"other": "x"})))[0]["purpose"])
            self.assertEqual(live.listing(root, self.kube(self.live_agent(labels={layout.PURPOSE_LABEL: "fixture"})))[0]["purpose"], "fixture")
            self.label(root)
            # Committed, and Flux has not applied the label yet (or the Agent is not there at all): already a fixture.
            self.assertEqual(live.listing(root, self.kube(self.live_agent()))[0]["purpose"], "fixture")
            self.assertEqual(live.listing(root, self.kube())[0]["purpose"], "fixture")

    def test_ls_leaves_fixtures_out_and_says_how_many(self):
        def row(agent, **more):
            return {"agent": agent, "identity": "agent", "live": True, "ready": True, "enabled": True, "purpose": None, "releases": 1, "readyReleases": [f"{agent}-1"], "runnable": f"{agent}-1"} | more

        rows = [row("real"), row("probe", purpose="fixture"), row("spent", purpose="fixture", enabled=False, readyReleases=[], runnable=None)]
        text = live.format_listing(rows)
        self.assertEqual(text.split("\n")[0].split(), ["AGENT", "IDENTITY", "READY", "RELEASES", "RUNNABLE", "RELEASE"])
        self.assertIn("real-1", text)
        self.assertNotIn("probe", text)
        self.assertNotIn("spent", text)
        self.assertEqual(text.split("\n")[-1], "2 test fixtures not shown; `ls --all` lists every agent")
        everything = live.format_listing(rows, fixtures=True).split("\n")
        self.assertEqual(len(everything), 4)  # the head and three agents; nothing is left out, so no last line
        self.assertEqual(everything[0].split()[-1], "PURPOSE")
        self.assertEqual([line.split()[-1] for line in everything[1:]], ["use", "fixture", "fixture"])
        self.assertEqual(everything[3].split()[:3], ["spent", "agent", "off"])  # its Agent is Ready, yet nothing can run
        # Only fixtures: the head and the count, and no fixture without --all.
        self.assertEqual(live.format_listing(rows[1:2]).split("\n")[1], "1 test fixture not shown; `ls --all` lists every agent")
        self.assertNotIn("not shown", live.format_listing(rows[:1]))

    def test_ls_all_reaches_the_table_and_json_carries_every_row(self):
        rows = [{"agent": "probe", "purpose": "fixture"}]
        for argv, shown in ((["ls"], False), (["ls", "--all"], True)):
            with patch.object(live, "listing", return_value=rows), patch.object(live, "format_listing", return_value="TABLE") as table, patch.object(live, "Kube"), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(argv), 0)
            table.assert_called_once_with(rows, fixtures=shown)
        out = io.StringIO()
        with patch.object(live, "listing", return_value=rows), patch.object(live, "Kube"), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["ls", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["agents"], rows)

    def test_state_counts_fixtures_and_names_what_is_switched_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp))
            fixture = {layout.PURPOSE_LABEL: "fixture"}
            self.label(root)  # `sample` is a fixture by the commit; Flux has not applied its label yet
            agents = [self.live_agent(name="real"), self.live_agent(), self.live_agent(labels=fixture, enabled=False, name="spent")]
            kube = FakeKube({
                ("kustomizations.kustomize.toolkit.fluxcd.io", None, "flux-system"): {"items": []},
                ("pods", None, "agent-platform"): {"items": []},
                ("pods", None, "tenant-test"): {"items": []},
                ("agents", None, "tenant-test"): {"items": agents},
                ("agentreleases", None, "tenant-test"): {"items": []},
            })
            snap = state.snapshot(root, kube, prs=False)
        self.assertEqual(snap["tenants"]["tenant-test"]["agents"], {"total": 3, "fixtures": 2, "switchedOff": ["spent"], "notReady": []})
        text = state.format_snapshot(snap)
        self.assertIn("agents    1 for use, 2 test fixtures; not Ready: none", text)
        self.assertIn("switched off      spent", text)

    def test_the_fixtures_of_this_repository_are_exactly_the_listed_ones(self):
        dirs = layout.agent_dirs(ROOT)
        self.assertEqual(sorted(d.agent for d in dirs if layout.purpose(d) == layout.FIXTURE), FIXTURES)
        self.assertEqual(sorted(d.agent for d in dirs if layout.purpose(d) is None), ["db-admin", "investigator"])
        # A fixture that is still on must stay stageable: its patch sits above the list that ends the file.
        for d in dirs:
            if layout.purpose(d) == layout.FIXTURE and not layout.switched_off(d):
                layout.listed_resources(d.kustomization)


if __name__ == "__main__":
    unittest.main()

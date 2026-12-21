"""The skills under .agents/skills follow the Agent Skills specification and
this repository's conventions (.agents/skills/README.md).

The specification part: frontmatter keys, the `name` rules, the description
length and the 500-line limit (https://agentskills.io/specification). The
repository part: one skills tree that both Claude Code and Codex load, one
instruction file, a fixed set of sections, and no reference to a file, `just`
recipe or skill that does not exist.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".agents/skills"
AGENTS_MD = ROOT / "AGENTS.md"

SPEC_KEYS = {
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
}
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
SECTIONS = [
    "When to use",
    "Before you start",
    "Steps",
    "Verify",
    "Approval points",
    "Hand off",
    "Gotchas",
]
BUNDLE_DIRS = ("references", "assets", "scripts")
REPO_PATH_PREFIXES = ("docs/", "infrastructure/", "tests/", ".claude/", ".agents/")
# Codex stops reading instructions at 32 KiB by default; leave headroom.
AGENTS_MD_MAX_BYTES = 24 * 1024

SKILL_DIRS = sorted(p for p in SKILLS.iterdir() if p.is_dir())
SKILL_NAMES = {p.name for p in SKILL_DIRS}
ids = [p.name for p in SKILL_DIRS]


def split(skill: Path) -> tuple[dict, str]:
    text = (skill / "SKILL.md").read_text()
    assert text.startswith("---\n"), "frontmatter must start on line 1"
    _, front, body = text.split("---\n", 2)
    return yaml.safe_load(front), body


FENCE = re.compile(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```", flags=re.S | re.M)


def prose(text: str) -> str:
    """The text with fenced blocks removed."""
    return FENCE.sub("", text)


def code(text: str) -> list[str]:
    """Inline code spans and the lines of fenced blocks."""
    out: list[str] = []
    for block in FENCE.findall(text):
        out.extend(block.splitlines())
    out.extend(re.findall(r"`([^`\n]+)`", prose(text)))
    return out


def section(body: str, title: str) -> str:
    match = re.search(
        rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", body, flags=re.S | re.M
    )
    return match.group(1) if match else ""


def just_recipes() -> set[str]:
    names = set()
    for line in (ROOT / "justfile").read_text().splitlines():
        match = re.match(r"@?([a-z][a-z0-9_-]*)\b[^:=]*:(?!=)", line)
        if match:
            names.add(match.group(1))
    return names


def test_there_are_skills():
    assert SKILL_DIRS


def test_claude_code_reads_the_same_tree():
    link = ROOT / ".claude/skills"
    assert link.is_symlink(), ".claude/skills must be a symlink, not a second copy"
    assert link.resolve() == SKILLS.resolve()


def test_agents_md_is_the_only_instruction_file():
    tracked = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split("\0")
    stray = [f for f in tracked if Path(f).name in {"CLAUDE.md", "CLAUDE.local.md"}]
    assert not stray, f"Claude Code stops reading AGENTS.md when these exist: {stray}"
    assert AGENTS_MD.stat().st_size <= AGENTS_MD_MAX_BYTES


def test_agents_md_lists_every_skill():
    text = AGENTS_MD.read_text()
    listed = set(re.findall(r"\| `([a-z0-9-]+)` \|$", text, flags=re.M))
    assert listed == SKILL_NAMES


@pytest.mark.parametrize("skill", SKILL_DIRS, ids=ids)
def test_frontmatter_follows_the_specification(skill: Path):
    front, _ = split(skill)
    assert set(front) <= SPEC_KEYS, (
        f"keys outside the specification: {set(front) - SPEC_KEYS}"
    )
    name, description = front["name"], front["description"]
    assert name == skill.name
    assert len(name) <= 64 and NAME.fullmatch(name)
    assert isinstance(description, str) and 1 <= len(description) <= 1024
    if "compatibility" in front:
        assert 1 <= len(front["compatibility"]) <= 500


@pytest.mark.parametrize("skill", SKILL_DIRS, ids=ids)
def test_skill_md_is_short_enough(skill: Path):
    assert len((skill / "SKILL.md").read_text().splitlines()) <= 500


@pytest.mark.parametrize("skill", SKILL_DIRS, ids=ids)
def test_sections_follow_the_template(skill: Path):
    _, body = split(skill)
    assert re.findall(r"^## (.+)$", prose(body), flags=re.M) == SECTIONS


@pytest.mark.parametrize("skill", SKILL_DIRS, ids=ids)
def test_hand_off_names_real_skills(skill: Path):
    _, body = split(skill)
    hand_off = section(body, "Hand off")
    named = {t for t in re.findall(r"`([^`\n]+)`", hand_off) if NAME.fullmatch(t)}
    assert named <= SKILL_NAMES, f"not skills: {named - SKILL_NAMES}"
    assert skill.name not in named
    assert named or "None" in hand_off, "name the next skill or say None"


@pytest.mark.parametrize("skill", SKILL_DIRS, ids=ids)
def test_bundled_files_are_linked_and_exist(skill: Path):
    text = (skill / "SKILL.md").read_text()
    linked = {
        target.split("#")[0]
        for target in re.findall(r"\]\(([^)\s]+)\)", text)
        if not re.match(r"[a-z]+:", target) and not target.startswith("#")
    }
    for target in linked:
        assert (skill / target).exists(), f"broken link: {target}"
        assert (skill / target).resolve().is_relative_to(skill.resolve()), (
            f"{target}: link only to files inside the skill; name other files by repository path"
        )
    bundled = {
        str(f.relative_to(skill))
        for d in BUNDLE_DIRS
        for f in (skill / d).rglob("*")
        if f.is_file()
    }
    assert bundled <= linked, f"never linked from SKILL.md: {sorted(bundled - linked)}"


@pytest.mark.parametrize("skill", SKILL_DIRS, ids=ids)
def test_references_do_not_chain(skill: Path):
    for ref in (skill / "references").glob("**/*.md"):
        for target in re.findall(r"\]\(([^)\s]+)\)", ref.read_text()):
            if re.match(r"[a-z]+:", target) or target.startswith("#"):
                continue
            resolved = (ref.parent / target.split("#")[0]).resolve()
            assert not resolved.is_relative_to((skill / "references").resolve()), (
                f"{ref.name} links on to {target}; keep references one level deep"
            )


@pytest.mark.parametrize("skill", SKILL_DIRS, ids=ids)
def test_named_repository_paths_exist(skill: Path):
    missing = []
    for md in skill.rglob("*.md"):
        for token in code(md.read_text()):
            for word in token.split():
                word = word.rstrip(".,;:)").lstrip("(")
                if not word.startswith(REPO_PATH_PREFIXES):
                    continue
                if re.search(r"[<>*{}$\[\]]|\.\.\.", word):
                    continue  # a pattern or a placeholder, not one file
                if not (ROOT / word.split("#")[0]).exists():
                    missing.append(f"{md.relative_to(skill)}: {word}")
    assert not missing, missing


@pytest.mark.parametrize("skill", SKILL_DIRS, ids=ids)
def test_named_just_recipes_exist(skill: Path):
    recipes = just_recipes()
    unknown = []
    for md in skill.rglob("*.md"):
        for token in code(md.read_text()):
            for name in re.findall(r"(?:^|[\s;&|(])just\s+([a-z][a-z0-9_-]*)", token):
                if name not in recipes:
                    unknown.append(f"{md.relative_to(skill)}: just {name}")
    assert not unknown, unknown


def test_gitops_change_names_every_directory_the_databases_root_imports():
    """A directory imported by a root belongs to that root, wherever it sits."""
    root = ROOT / "infrastructure/gitops/apps/databases/kustomization.yaml"
    imported = [
        Path(entry).name
        for entry in yaml.safe_load(root.read_text())["resources"]
        if entry.startswith("../")
    ]
    assert imported, "the databases root imports nothing; the skill's table is out of date"
    table = (SKILLS / "gitops-change/SKILL.md").read_text()
    row = next(
        line
        for line in table.splitlines()
        if [cell.strip() for cell in line.split("|")][2:3] == ["`databases`"]
    )
    for name in imported:
        assert f"`{name}/`" in row, f"{name}/ is applied by `databases` and the table does not say so"

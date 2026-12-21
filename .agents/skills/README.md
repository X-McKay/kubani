# Skills

One directory per task, in the [Agent Skills](https://agentskills.io/specification)
format. Codex reads this directory itself. Claude Code reads it through the
symlink `.claude/skills`, so both tools load the same files. `AGENTS.md` at
the repository root maps each task to the skill to start with.

`tests/test_skills.py` enforces everything on this page that can be checked;
`just test tests/test_skills.py` runs it.

## What goes where

| Layer | Holds | Example |
|---|---|---|
| `AGENTS.md` and `.claude/rules/` | What is always true | Secrets are SOPS-encrypted |
| A skill | How to do one task, start to verified finish | Rotate a credential |
| `docs/` | How the system works and why | How Flux decrypts a Secret |

A procedure is written once, in a skill. Rules and docs link to the skill
rather than repeat its steps.

## Conventions

1. **A skill orchestrates; `just` executes.** A step is a `just` recipe, an
   edit, a read-only command or a pull request. Logic belongs in `infrastructure/scripts/`, where
   pytest and CI cover it. Add a `scripts/` directory to a skill only for a
   helper that nothing outside the skill calls.
2. **One skill is one unit of work that ends in a check.** If a task needs
   three skills read from start to finish, they are too narrow; if a skill
   reads like a guide, it is too wide. Entering another skill for one step
   is how they chain, and does not count.
3. **The name says the task.** Codex may list names without descriptions.
   The description says what the skill does and when to use it, with the
   words someone would use when asking.
4. **Only what both tools support.** The frontmatter keys are `name`,
   `description`, `license`, `compatibility`, `metadata` and `allowed-tools`.
   No forked contexts, inline shell or tool-specific variables.
5. **`SKILL.md` stays under 500 lines.** Detail that is needed only
   sometimes goes in `references/`, linked with the condition for reading it
   ("read `references/rotation.md` when the credential is already live").
   A reference does not link to another reference. Templates and other files
   the task copies go in `assets/`.
6. **Paths are checked.** Link a file inside the skill with a relative
   markdown link. Name a file elsewhere in the repository by its path from
   the repository root in backticks. Both must exist.

## Layout of a skill

```text
<name>/
├── SKILL.md          required
├── references/       optional: detail read on a stated condition
├── assets/           optional: templates the task copies
└── scripts/          optional: helpers only this skill uses
```

## Template

Every `SKILL.md` has these seven sections, in this order, so the hand-off is
always in the same place.

```markdown
---
name: <directory name>
description: <what it does and when to use it, under 1024 characters>
---

# <Title>

<One or two sentences: what this achieves and why it is done this way.>

## When to use

<The task. Then "Something else applies when:" and the neighbouring skill
to use instead for each case that is not this one.>

## Before you start

<Inputs to have, and the state to read first.>

## Steps

1. <A `just` recipe, an edit, a read-only command or a pull request. One
   action per step.>

## Verify

<What must be observed before the task is called done.>

## Approval points

<The steps that need the operator, or "None". Opening and merging a pull
request is one wherever the skill ends in a pull request.>

## Hand off

<The next skill, by name in backticks, and what to carry to it. Or "None:
this is the end of the chain.">

## Gotchas

<What has gone wrong before, and how to recognise it.>
```

In "Hand off", backticks around a bare lowercase name mean a skill, and the
test checks that the skill exists. Write anything else there with its
arguments or path, for example `` `just capacity` ``.

## Workflows

A workflow is a chain of skills followed through "Hand off". Neither tool
has a mechanism for one skill to call another, so the chain is this written
convention: finish the skill, read its "Hand off", load the skill it names.

A step can also send the reader into another skill and back: "that is
`sops-secret`", or "follow `gitops-change` from its preview step". The
second form enters at a named step. The skill entered says at the top of
its steps what the caller is assumed to have done.

## Adding or changing a skill

1. Copy the template into `.agents/skills/<name>/SKILL.md`.
2. Add a row to the table in `AGENTS.md`.
3. Move the procedure out of the rule or doc it came from and leave a link.
4. `just test tests/test_skills.py`.

Every skill is on the template; the test has no exemptions.

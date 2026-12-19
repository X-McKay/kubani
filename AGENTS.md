# AGENTS.md

Entry point for coding agents (Codex, Claude Code and others) working in this
repository. The instructions themselves live under `.claude/` so there is one
copy; read them from there whichever tool you are.

## Read first

- [.claude/CLAUDE.md](.claude/CLAUDE.md): working principles, repository
  layout, common commands and the edit, validate, push, verify workflow.
- [.claude/rules/](.claude/rules/): rules by area. `secrets.md` applies to
  every change; `gitops.md`, `kubernetes.md`, `auth.md`, `commits.md` and
  `agent-platform.md` apply when you touch those areas.
- [.claude/skills/](.claude/skills/): step-by-step procedures, one
  `SKILL.md` each (inference releases, incident capture, host maintenance,
  gateway onboarding, Authentik apps). Read the matching one before starting
  that kind of work.

## Guards that apply to every tool

- The pre-commit and pre-push git hooks and CI refuse an unencrypted
  Kubernetes Secret. `just hooks-check` confirms the hooks are installed in
  this clone; `just pre-push-check` runs everything that needs no cluster.
- Never read, print or copy `age.key`. Pass it to SOPS by path only
  (`SOPS_AGE_KEY_FILE=age.key sops ...`).
- Cluster state changes go through `infrastructure/gitops/` and Flux. Use
  `kubectl` to inspect, and to write only where
  [.claude/rules/kubernetes.md](.claude/rules/kubernetes.md) says direct
  writes are expected.

## Guards specific to Claude Code

`.claude/settings.json` and the scripts in `.claude/hooks/` enforce part of
the above for Claude Code; the boundary is described in
[docs/infrastructure/operations/claude-guards.md](docs/infrastructure/operations/claude-guards.md).
Other tools do not run those hooks, so the same boundary is yours to keep by
hand: when an action is on that document's blocked list, stop and hand the
command to the operator.

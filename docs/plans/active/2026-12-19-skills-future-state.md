# Skills: inventory and future state — 2026-12-19

**Status:** in progress. Requested by Al on 2026-12-19: build the skills out
to the [Agent Skills specification](https://agentskills.io/specification),
hold the procedures in them, and chain them into workflows for Claude Code
and Codex. Al accepted the recommendations in section 10 the same day and
asked to review each skill change on its own, so every new or refitted skill
is its own commit. Step 1 of section 9 is done.

## 1. What the specifications fix

Read on 2026-12-19 from agentskills.io, the Claude Code skills reference and
the Codex skills documentation.

| Point | Rule | Consequence here |
|---|---|---|
| Shape | A skill is a directory with `SKILL.md`, and optionally `scripts/`, `references/`, `assets/` | Every skill is a directory, never a single loose file |
| Frontmatter | `name` (1 to 64 characters, lowercase, digits and hyphens, equal to the directory name) and `description` (1 to 1024 characters, what and when) are required; `license`, `compatibility`, `metadata`, `allowed-tools` are optional; nothing else is in the specification | Keep to these six fields |
| Size | `SKILL.md` under 500 lines and about 5,000 tokens; detail goes in referenced files, one level deep, each named with the condition for reading it | Long procedures split into `references/` |
| Where Codex looks | `.agents/skills/` from the working directory up to the repository root; it follows symlinked skill folders | `.agents/` is ignored by git today |
| Where Claude Code looks | `.claude/skills/<name>/`; an entry may be a symlink to a directory elsewhere. It does not read `.agents/skills/` | One tree, reached from `.claude/skills` by a link |
| Listing | Codex lists skill names without descriptions by default; Claude Code lists descriptions within a budget | The name has to say the task |
| Chaining | Neither specification nor tool defines one skill calling another | Chain by a written hand-off, section 4 |
| Claude-only features | `context: fork`, inline shell (`!` commands), `${CLAUDE_SKILL_DIR}`, `disable-model-invocation` | Not used in shared skills, with one exception in section 8 |
| Legacy commands | `.claude/commands/*.md` still load; the reference says to prefer skills | Convert the four that exist |
| Shared instructions | Claude Code (2.1.277 and later) reads `AGENTS.md` itself when no `CLAUDE.md`, `.claude/CLAUDE.md` or `CLAUDE.local.md` exists in the working directory or above; `.claude/rules/` still loads beside it | `AGENTS.md` alone, no `CLAUDE.md` |
| Codex instructions | `AGENTS.md` from the repository root down to the working directory, 32 KiB combined by default, no import syntax; it does not read `.claude/rules/` | What must bind both tools sits in `AGENTS.md` or a skill |

### Checked on rig0, 2026-12-19

Claude Code 2.1.353, in a throwaway repository outside this one:

| Layout | `AGENTS.md` read | `.claude/rules/` read | Skill in `.agents/skills/` listed |
|---|---|---|---|
| `AGENTS.md`, no `.claude/` | yes | n/a | **no** |
| `AGENTS.md`, `.claude/skills/<name>` a symlink per skill | yes | n/a | yes |
| `AGENTS.md`, `.claude/rules/`, `.claude/skills` one symlink to `../.agents/skills` | yes | yes | yes |

The last row is the layout proposed here. The single directory symlink works
but is not documented; the per-skill symlink is documented and is the
fallback. Codex 0.162.1 on rig0 carries the `.agents/skills` path in its
binary; no Codex session was run.

## 2. Inventory

### Skills (5), in `.claude/skills/`

| Skill | Lines | Conforms | Notes |
|---|---|---|---|
| `inference-release` | 108 | yes | Carries a "Phase 1 gate" table that belongs to the roadmap plan; the change-record template lives in a doc |
| `host-maintenance` | 97 | yes | Written for sparky only; says "stage 1.7 of the roadmap" |
| `gateway-onboard` | 72 | yes | "Phase 2" and "Phase 4" wording |
| `incident-capture` | 58 | yes | Sound; ends without writing the incident record |
| `authentik-app` | 57 | yes | Sends the reader to a doc for the worked examples |

All five are a single `SKILL.md`: no `scripts/`, `references/` or `assets/`.
None names the skill that follows it.

### Commands (4), in `.claude/commands/`

`cluster-status`, `validate`, `troubleshoot`, `preflight`. None has
frontmatter, so each is listed by its title alone and Codex does not see them.

### A third format: `infrastructure/sops/`

`TEMPLATE.md` and two `SOP.md` files (`cluster-health-check`,
`incident-response`) with skill-like frontmatter. They name Temporal workflows
and Discord reporting that left this repository; nothing references them.
`CLAUDE.md` describes the directory as "Encrypted secret material policy",
which it is not.

### Procedures held in rules

| Rule | Procedure inside it |
|---|---|
| `secrets.md` | Encrypt a new secret, read one, rotate a credential (7 steps), respond to a secret found in git (6 steps) |
| `agent-platform.md` | Start of a session, the release lifecycle |
| `gitops.md` | Image tag checks, starting a new service |
| `kubernetes.md` | vLLM stall recognition and recovery, pod debugging |

### Procedures held in guides

| Guide | Procedure |
|---|---|
| `configuration/agent-operations.md` | New agent to first session; new version; running a session and reading its failures; adding a tenant |
| `configuration/mcp-backend-registry.md` | Register an MCP server |
| `inference/release-process.md` | The benchmark-gated release and its change record |
| `operations/release-process.md` | Platform releases (Traefik, Authentik, PostgreSQL, Longhorn, agentgateway) |
| `operations/postgresql-backup-recovery.md` | Backup copy and isolated restore |
| `operations/node-maintenance.md` | Node reboot |
| `gitops/guides/deploying-services.md` | Scaffold, validate, deploy and verify a service |
| `configuration/secrets.md` | The SOPS workflow at length |

### What already executes the steps

73 `just` recipes over tested scripts in `infrastructure/scripts/`. This is
the strongest part of the tooling and the future state keeps it as the one
place steps run.

## 3. Design rules

1. **Three layers, one job each.** A rule states what is always true. A skill
   states how to do one task. A guide explains how the system works. A
   procedure exists once, in a skill; rules and guides link to it.
2. **Skills orchestrate; `just` executes.** A step is a `just` recipe or a
   pull request. Logic stays in `infrastructure/scripts/`, where pytest and CI
   already cover it. A skill's `scripts/` holds only a helper that nothing
   else calls.
3. **One skill is one unit of work that ends in a check.** Not so narrow that
   a task needs three skills loaded, not so wide that it reads like a guide.
4. **One tree and one instruction file for both tools.** `.agents/skills/`
   holds the skills and `.claude/skills` is one symlink to it. `AGENTS.md` is
   the only instruction file; there is no `CLAUDE.md`.
5. **The name says the task**, because Codex may list names alone.
6. **Only what both tools support.** No forked contexts, no inline shell.

## 4. Chaining

Every `SKILL.md` has the same sections, so a hand-off is always in the same
place:

| Section | Holds |
|---|---|
| When to use | The task, and the neighbouring skill to use instead when it is not this one |
| Before you start | Inputs and the state to read first |
| Steps | Numbered; each a `just` recipe, an edit, or a pull request |
| Verify | What must be observed before the task is called done |
| Approval points | The steps that need the operator, matching the guard's approval list |
| Hand off | The next skill by name, and what to carry to it |
| Gotchas | What has gone wrong before |

Each workflow has one entry skill; the chain is followed through "Hand off".
`AGENTS.md` carries a table from task to entry skill.

| Workflow | Chain |
|---|---|
| Any manifest change | `gitops-change` → `change-preflight` → pull request → `cluster-health` |
| New service | `new-service` → `authentik-app` for a browser sign-in → `sops-secret` if it has credentials → `gitops-change` → ... |
| Credential rotation | `sops-secret` → `gitops-change` → `cluster-health` |
| Secret found in git | `secret-leak-response` → `sops-secret` |
| Inference change | `inference-release` → `gitops-change` for each stage → back to `inference-release` to measure and decide |
| Engine stall | `cluster-health` → `troubleshoot` → `incident-capture` → `gitops-change` if a fix follows |
| Host window | `host-maintenance` → `inference-release` (drift run) → `cluster-health` |
| New agent | `agent-tenant` if the tenant is new → `agent-onboard` → `agent-release` → `agent-session` |
| New agent version | `agent-release` → `agent-session` |
| New MCP server | `mcp-backend-register` → `gateway-onboard` → `authentik-app` → `agent-release` for the agents that use it |
| Platform upgrade | `platform-release` → `gitops-change` → `cluster-health` |

## 5. Future state: 20 skills

Status: **keep** (refit to the template), **from command**, **new**.

| Skill | Status | Content comes from | Bundled files |
|---|---|---|---|
| **Everyday** | | | |
| `gitops-change` | new | `rules/gitops.md`, the workflow in `CLAUDE.md`, deploying-services steps 2 to 4 | `references/manifest-standards.md`, `references/image-tags.md` |
| `change-preflight` | from command `preflight` | the command | none |
| `cluster-health` | from commands `cluster-status` and `validate`, merged | both commands | `references/checks.md` |
| `troubleshoot` | from command | the command, `rules/kubernetes.md` debugging | `references/` one file per area: nodes, pods, network, gitops, tls, storage, inference |
| `sops-secret` | new | `rules/secrets.md`, `configuration/secrets.md` | `references/rotation.md`, `references/read-a-value.md` |
| `secret-leak-response` | new, operator-led | `rules/secrets.md` | none |
| **Services and access** | | | |
| `new-service` | new | `just new-service`, deploying-services step 1, the gitops checklist | `references/checklist.md` |
| `authentik-app` | keep | as now | `references/blueprint-entries.md` (the entry shapes and the removal order); refitted 2026-12-21 with `just authentik-status` and a blueprint test |
| `gateway-onboard` | keep | models only: refitted 2026-12-21. Client keys are not a routine step (nothing checks them), and the MCP and `agents/` parts wait for the agent platform redo | `references/model-backend.md` |
| `mcp-backend-register` | new | `configuration/mcp-backend-registry.md`, `just mcp` | `references/identity.md` |
| **Inference and hosts** | | | |
| `inference-release` | keep | refitted 2026-12-21; the gate table is a reference, by kind of change and without phase numbers | `references/stage-gates.md` |
| `incident-capture` | keep | refitted 2026-12-21, with a check that the bundle holds the running pod's log | none |
| `host-maintenance` | keep | refitted 2026-12-21, for sparky; operator-led | none |
| `host-provision` | new, operator-led | written 2026-12-21 from the playbooks and roles; an agent runs the dry run, the operator every run that changes a host. Built without the frontmatter exception of section 8 | `references/rig0.md`, `references/new-node.md` |
| **Agent platform** | | | |
| `agent-onboard` | new | agent-operations procedure 1, registering a repository | `references/register.md` |
| `agent-release` | new | agent-operations procedure 2, the approval gates in `rules/agent-platform.md` | `references/approval-gates.md` |
| `agent-session` | new | agent-operations "Running a session" | `references/session-failures.md`, `references/consent.md` |
| `agent-tenant` | new | agent-operations "Tenants" | none |
| **Platform and recovery** | | | |
| `platform-release` | new | written 2026-12-21; the change-record template stays in the process document, as it does for inference | `references/components.md` |
| `postgres-restore` | new | written 2026-12-21, with `just restore-drill-stage`; a restore over the live database has no rehearsed procedure and the skill says so | `references/real-loss.md` |

Left as runbooks in `docs/`, reached through `troubleshoot`: registry storage
recovery, the flannel and UFW pages, the GB10 hang page, and the take and
return of agent authority, which are a signed-in person's commands.

## 6. Changes outside the skills

**Deleted**
- `.claude/commands/` (four files, each becomes or joins a skill).
- `infrastructure/sops/` (three files), and the wrong line in the `CLAUDE.md`
  layout.

**Slimmed**
- `rules/secrets.md` keeps the critical rules, key facts, enforcement layers
  and patterns to watch; its four procedures move to `sops-secret` and
  `secret-leak-response`.
- `rules/kubernetes.md` keeps the kubeconfig rule, the write boundary and
  "never on Flux-managed workloads"; stall recognition and debugging move to
  `troubleshoot` and `incident-capture`. The namespace list stays once, in
  `rules/gitops.md`.
- `rules/agent-platform.md` keeps the invariants; the lifecycle moves to the
  four agent skills.
- Each guide in section 2 keeps its explanation and links to the skill for
  the steps. `agent-operations.md` loses the most.

**Instructions**
- `AGENTS.md` becomes the only instruction file: principles, layout,
  commands, workflow, the invariants, the task-to-skill table.
  `.claude/CLAUDE.md` is deleted. No `CLAUDE.local.md` may be added beside
  it, because one stops Claude Code reading `AGENTS.md`.
- The invariants left in `.claude/rules/` after the slimming above move into
  `AGENTS.md` too, because Codex never reads the rules directory. Today the
  rules, `CLAUDE.md` and `AGENTS.md` total 31.5 KB against Codex's 32 KiB
  limit; with the procedures in skills the single file should be near 8 KB.
  Domain detail that is not an invariant (the auth decision table, the agent
  platform's settled decisions) goes to the matching skill's `references/`.
- `.claude/` is then only what is specific to Claude Code: `settings.json`,
  `hooks/`, the auto-mode file and the `skills` symlink.
- `.gitignore` stops ignoring `.agents/skills/`.

## 7. Directory structure

```text
AGENTS.md                          the only instruction file: invariants, commands,
                                   task -> entry skill table
.agents/
└── skills/
    ├── README.md                  conventions and the SKILL.md template
    ├── gitops-change/
    │   ├── SKILL.md
    │   └── references/
    │       ├── manifest-standards.md
    │       └── image-tags.md
    ├── change-preflight/SKILL.md
    ├── cluster-health/
    │   ├── SKILL.md
    │   └── references/checks.md
    ├── troubleshoot/
    │   ├── SKILL.md
    │   └── references/{nodes,pods,network,gitops,tls,storage,inference}.md
    ├── sops-secret/
    │   ├── SKILL.md
    │   └── references/{rotation,read-a-value}.md
    ├── secret-leak-response/SKILL.md
    ├── new-service/
    │   ├── SKILL.md
    │   └── references/checklist.md
    ├── authentik-app/
    │   ├── SKILL.md
    │   ├── references/examples.md
    │   └── assets/{oidc-application,proxy-application}.yaml
    ├── gateway-onboard/
    │   ├── SKILL.md
    │   └── references/backends.md
    ├── mcp-backend-register/
    │   ├── SKILL.md
    │   └── references/identity.md
    ├── inference-release/
    │   ├── SKILL.md
    │   ├── assets/change-record.md
    │   └── references/{gb10-images,model-manifest}.md
    ├── incident-capture/SKILL.md
    ├── host-maintenance/
    │   ├── SKILL.md
    │   └── references/{sparky-gb10,drain-effects}.md
    ├── host-provision/
    │   ├── SKILL.md
    │   └── references/{rig0,new-node}.md
    ├── agent-onboard/
    │   ├── SKILL.md
    │   └── references/register.md
    ├── agent-release/
    │   ├── SKILL.md
    │   └── references/approval-gates.md
    ├── agent-session/
    │   ├── SKILL.md
    │   └── references/{session-failures,consent}.md
    ├── agent-tenant/SKILL.md
    ├── platform-release/
    │   ├── SKILL.md
    │   └── references/components.md
    └── postgres-restore/
        ├── SKILL.md
        └── references/real-loss.md
.claude/                           Claude Code only
├── hooks/
├── settings.json
├── automode.rig0.json
└── skills -> ../.agents/skills    one symlink
tests/
└── test_skills.py
```

No `scripts/` directory appears because no helper is yet needed that a `just`
recipe does not already provide. One gap would justify a recipe, not a skill
script: `just secret-encrypt <target>`, generalising what `gateway_key.sh`
does for gateway keys (stage outside the tree, encrypt, shred).

## 8. Keeping them consistent

`tests/test_skills.py`, run by `just test` and CI, fails when:

- a `name` breaks the specification or differs from its directory; a
  description is empty or over 1024 characters; a frontmatter key is outside
  the six allowed;
- `SKILL.md` is over 500 lines or lacks one of the seven sections;
- a linked file is missing, a file in `references/` or `assets/` is linked
  from nowhere, or a reference links onward to another reference;
- a `just` recipe named in a skill does not exist;
- a skill named under "Hand off" does not exist;
- `.claude/skills` does not resolve to `.agents/skills`, a `CLAUDE.md` exists
  anywhere in the tree, `AGENTS.md` is over 24 KB, or its table omits a skill.

`skills-ref validate` can run beside it in CI as the specification's own
check.

The five skills written before the template were refitted by 2026-12-21,
and the test's exemption list is gone.

One exception to "six fields only" was considered and not used: marking an
operator-led skill so that a model does not start it on its own. Codex has
`agents/openai.yaml` with `allow_implicit_invocation: false` for that;
Claude Code needs `disable-model-invocation: true` in the frontmatter, which
is outside the specification. Both operator-led skills were built without
it. An agent is often the one that finds a leaked value, or is asked whether
the hosts match the inventory, and hiding the skill would hide the
instruction to stop and hand the command to the operator. Each skill's steps
and approval points say which commands are the operator's.

## 9. Order of work

1. **Foundation.** Move the five skills to `.agents/skills/` and link
   `.claude/skills` to it, stop ignoring the directory, write the template
   and `test_skills.py`, move `CLAUDE.md` into `AGENTS.md` and delete it,
   delete `infrastructure/sops/`.
2. **Everyday.** Convert the four commands; write `gitops-change` and
   `sops-secret`; move the procedures out of the rules, the invariants into
   `AGENTS.md`, and delete `.claude/rules/`.
3. **Agent platform.** The four agent skills; cut `agent-operations.md` down
   to explanation. Deferred on 2026-12-21: the way agents are built and
   released is being redone, so `agent-release`, `agent-session` and
   `agent-tenant` wait for that. `agent-onboard` was written before the
   decision and describes the process as it is today.
4. **Services and inference.** `new-service`, `mcp-backend-register`; refit
   the five existing skills with their references and assets.
5. **Operator-led and recovery.** `host-provision`, `secret-leak-response`,
   `platform-release`, `postgres-restore`. Done 2026-12-21.

Still open: the three deferred agent skills and `mcp-backend-register`, and
the fold of `.claude/rules/` into `AGENTS.md` from step 2.

Each step is one pull request and leaves the tests green.

## 10. Decisions for Al

1. One directory symlink `.claude/skills -> ../.agents/skills`
   (recommended; works on 2.1.353, undocumented) or one symlink per skill
   (documented, 20 links kept in step by the test).
1a. Folding the rules into `AGENTS.md` and deleting `.claude/rules/`
   (recommended, so Codex is bound by the same invariants), or keeping
   path-scoped rules that only Claude Code reads.
2. Procedures move out of rules and guides into skills, one copy
   (recommended), or skills summarise and link to the guides.
3. The catalogue of 20: anything to cut, merge or add.
4. The one frontmatter exception in section 8.
5. Deleting `infrastructure/sops/`.
6. Adding `just secret-encrypt`.

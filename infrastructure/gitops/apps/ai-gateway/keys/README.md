# Gateway keys

No key has been issued, and nothing here is applied.

`just gateway-key <name>` generates a key and writes it, encrypted with SOPS,
to `<name>.enc.yaml` in this directory as the Secret `gateway-key-<name>` in
`ai-gateway`. It never prints the key. A Secret alone changes nothing: the
model hostnames (`ai.almckay.io`, `llm.almckay.io`, `llm-fast.almckay.io`,
`embeddings.almckay.io`) do not check keys, because no `AgentgatewayPolicy`
with `apiKeyAuthentication` exists. The tailnet is the only gate today.

Turning key checks on affects every client of those hostnames at once, so it
is a plan and an operator decision first, not a routine step. The intended
design is roadmap 3.2 in
`docs/plans/active/2026-09-29-inference-platform-roadmap.md`.

Never write a plaintext key, token or `kind: Secret` manifest here or
anywhere else in the repository (`.claude/rules/secrets.md`).

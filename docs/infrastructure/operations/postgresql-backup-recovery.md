# PostgreSQL backup and restore verification

How the PostgreSQL backup works, what it protects against, and why the
restore check is built the way it is. The steps for checking the backups,
running a restore drill and responding to lost data are in
`.agents/skills/postgres-restore/SKILL.md`.

Owner and stop authority: Al McKay

## Purpose and scope

PostgreSQL runs as one instance on `strix`, on a Longhorn volume with one
replica. The recovery copy is a retained local volume pinned to `rig0`.

This covers a daily logical `pg_dumpall`, encrypted backup retention,
integrity verification, and restoration into an isolated ephemeral PostgreSQL
instance. It does not provide point-in-time recovery, PostgreSQL high
availability, protection from simultaneous `strix` and `rig0` loss, or a
rehearsed restore over the live database.

## Recovery objectives

- Schedule and RPO objective: one successful copy every 24 hours at 02:00 UTC.
- Retention: the 14 most recent successful copies.
- RTO objective: two hours from operator start to a verified logical restore.
  The isolated restore of 2026-08-25 took seven seconds on a 16 MB dump; a
  restore over the live database has not been timed.
- Storage: a 2 GiB `local-path-retain` claim late-bound to `rig0`. In
  December 2026 a copy is about 54 MB, so 14 copies use about 760 MB.
- Placement: backup and restore-verification pods require hostname `rig0`.
- Source impact: one bounded `pg_dumpall` connection with 50m CPU / 64 MiB
  memory requested and a 15-minute Job deadline.

## Encryption

The copy is encrypted in flight, before it reaches `rig0`, with AES-256-CBC,
PBKDF2-SHA256, a random salt, and 200,000 iterations. To avoid a second
recovery secret, the current PostgreSQL administrator credential is the
encryption input. That value is passed only through the pod environment and
never appears in a command argument or log.

This is an intentional coupling: after a credential rotation, every backup
taken before it still needs the prior value, which survives only in the
history of the SOPS-encrypted Secret, until those backups expire. Before
anything depends on this for production, replace it with an independently
recoverable backup key or a managed backup system and exercise recovery again.

## Desired-state controls

- `local-path-retain` preserves the provisioned volume if its claim is removed.
- The CronJob writes only encrypted `.sql.gz.enc` files plus SHA-256
  sidecars to `/backups/postgresql` on `rig0`.
- Writes use a partial file, decrypt-and-gzip validation, an atomic rename, and
  then a checksum sidecar. Pruning removes a backup and its checksum together.
- The restore Job has zero retries, cannot reach PostgreSQL, and mounts the
  backup claim read-only.
- Both pods use a dedicated unprivileged ServiceAccount and neither mounts a
  Kubernetes service-account token.

## The restore verifier

The verifier initializes PostgreSQL only in a bounded `emptyDir` under a
runtime-unique bootstrap superuser, decrypts and restores the newest copy over
a Unix socket with TCP disabled, and checks that the known `authentik`
database, its user tables, and the restored `postgres` role exist. The unique
bootstrap identity prevents `pg_dumpall --clean` from attempting to drop the
current restore session. The verifier never writes to the source database or
the backup volume.

It is a Job, and a Job runs once. Three choices follow from that:

- **The name carries the digest of the script.** The ConfigMap and the Job are
  both named for it, and a test holds them to it, so the script that ran is
  the script that was reviewed. A new drill needs a new name;
  `just restore-drill-stage` dates the script and renames both. The Job's
  image is changed only in that same change: a Job that exists cannot be
  edited.
- **It has no time to live.** Automatic deletion would make Flux create the
  Job again and run a restore nobody asked for. The completed Job stays as
  the record until the next drill replaces it.
- **A failure is not retried.** The failed Job and its log are kept for
  diagnosis, and a fix arrives as a changed script under a new name.

The Job is not among the health checks of the `databases` Kustomization, so
a failed drill does not hold back anything else Flux applies.

### Replay-log limitation

The 2026-08-25 drill retained non-secret database and role names from
PostgreSQL `NOTICE` messages and sequence-result rows from the dump replay. It
retained no credential, password hash, or plaintext SQL. This does not
invalidate the restore result, but it is more than the intended evidence.

The correction is to suppress successful replay stdout and `NOTICE` messages
while preserving stderr failures, with a regression test that allows only the
expected summary lines. It changes the script, so it lands with a drill.

## Monitoring

Two Prometheus alerts cover the backup: `PostgresBackupFailed`, for a Job
that failed in the last 24 hours, and `PostgresBackupMissing`, when the last
success is more than 36 hours old. Both depend on Prometheus running. When it
is not, the freshness check in the skill is the only check.

## The old claim

The first backups went to a `postgres-backup` claim on `strix`. The CronJob no
longer writes to it, and it is still declared, with the annotation
`kubani.io/removal-condition: rig0-backup-and-isolated-restore-verified`.
That condition has been met since 2026-08-25. Removing it is a separate
reviewed change: confirm what the volume holds first, because its reclaim
policy is `Delete`.

## Related documentation

- `.agents/skills/postgres-restore/SKILL.md` — the checks, the drill, and
  what to do when data is lost
- [Maintenance calendar](maintenance-calendar.md) — the quarterly drill
- [Platform release process](release-process.md) — a PostgreSQL upgrade
- `docs/plans/archive/2026-09-05-starbase-decommission-tracker.md` — where the
  first exercise's evidence went

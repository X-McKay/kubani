---
name: postgres-restore
description: Use when asked whether the PostgreSQL backups are healthy, when the quarterly restore drill is due, before an upgrade that migrates a database (PostgreSQL itself, Authentik), or when PostgreSQL data has been lost or damaged. Covers the read-only freshness check, staging and reading a restore drill that proves the newest backup restores into an isolated instance, and what is and is not known about restoring over the live database.
---

# PostgreSQL restore

The cluster has one PostgreSQL. Its data is one Longhorn replica on strix,
and the only other copy is an encrypted dump taken each night onto rig0. A
backup that has never been restored is a hope, so the dump is proved by a
drill: a Job restores the newest copy into a throwaway PostgreSQL that
cannot reach the real one.

## When to use

- "Are the backups healthy?": steps 1 and 2.
- The restore drill is due. The maintenance calendar asks for one a
  quarter.
- An upgrade is about to migrate a database: PostgreSQL itself, or
  Authentik. Steps 1 and 2 at least; a drill if the last one is old.
- Data has been lost or damaged. Read
  [references/real-loss.md](references/real-loss.md) before doing anything.

Something else applies when:

- The backup Job is failing and the cause is not known: `troubleshoot`.
- The backup itself changes (schedule, retention, image): `gitops-change`.
- The PostgreSQL admin password is being rotated: `sops-secret`. Read the
  Gotchas here first; the backups are encrypted with that password.

## Before you start

- **Nothing is needed for steps 1 and 2.** They only read.
- **For a drill:** PostgreSQL is Ready, Flux is healthy (`just flux-status`),
  and rig0 is not under memory or disk pressure. The drill runs on rig0.
- **The last drill's record,** if anyone will want it. The new drill replaces
  the old Job, and its record goes with it:

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get job -n database \
    -l app.kubernetes.io/name=postgres-backup-restore-verification \
    -o custom-columns=NAME:.metadata.name,START:.status.startTime,DONE:.status.completionTime,OK:.status.succeeded
  ```

## Steps

1. Read when the backup last succeeded. Older than 36 hours is stale, which
   is also where the `PostgresBackupMissing` alert fires:

   ```bash
   KUBECONFIG=/home/al/.kube/config kubectl get cronjob postgres-backup -n database \
     -o jsonpath='{.status.lastSuccessfulTime}{"\n"}'
   ```

2. Read the newest successful Job's log. It lists every copy held, by date
   and size:

   ```bash
   job=$(KUBECONFIG=/home/al/.kube/config kubectl get jobs -n database -o json | jq -r '
     [.items[] | select(any(.metadata.ownerReferences[]?; .name=="postgres-backup")) | select(.status.succeeded==1)]
     | sort_by(.status.completionTime) | last | .metadata.name')
   KUBECONFIG=/home/al/.kube/config kubectl logs -n database "job/$job" --tail=20
   ```

   Expect `Encrypted backup and checksum written`, then up to 14 files. A
   missing date is a night with no copy. A size far from its neighbours is
   worth a question. If the question was only whether the backups are
   healthy, stop here and answer it.

3. Stage the drill. This edits one manifest and touches nothing else:

   ```bash
   just restore-drill-stage
   ```

   It writes the date into the verifier's script and renames the ConfigMap
   and the Job to the script's new digest. A Job runs once, so a new name is
   what makes Flux run it again.

4. Check the manifest, then take the change to a pull request: follow
   `gitops-change` from its preview step for the `databases` Kustomization,
   then `change-preflight`.

   ```bash
   just test tests/test_postgres_backup_recovery.py tests/test_restore_drill.py
   ```

5. The merge runs the drill. Flux removes the old Job and creates the new
   one on rig0. The August 2026 drill took seven seconds; the Job's deadline
   is twenty minutes.

6. Read the result as soon as the Job finishes:

   ```bash
   KUBECONFIG=/home/al/.kube/config kubectl get job -n database \
     -l app.kubernetes.io/name=postgres-backup-restore-verification
   KUBECONFIG=/home/al/.kube/config kubectl logs -n database \
     -l app.kubernetes.io/name=postgres-backup-restore-verification --tail=3
   ```

7. Tell the operator the Job's name, how long it took, and the last line of
   its log. The completed Job is the record, and it stays until the next
   drill replaces it.

## Verify

- The Job shows `1/1` completions from one pod, and that pod ran on rig0.
- The last log line reads `Isolated restore verified: databases=N, roles=N,
  application_tables=N` with all three above zero. No earlier drill's
  numbers were kept, so write these down: the next drill compares against
  them, and a number that has fallen needs an explanation.
- PostgreSQL was not disturbed: its pod has the restart count it had before.

  ```bash
  KUBECONFIG=/home/al/.kube/config kubectl get pod postgresql-0 -n database
  ```

- The `databases` Kustomization is Ready at the merge commit.

## Approval points

- Opening and merging the pull request. The merge is what runs the drill.
- An extra backup outside the schedule, which is a Job created by hand from
  the CronJob. In Claude Code the hook refuses writes in `database`; hand
  the command to the operator.
- Every action in the real-loss reference.

## Hand off

- For the drill's pull request: `change-preflight`, then `cluster-health`
  once it is merged.
- If the drill fails: `troubleshoot`, with the Job and its log left in
  place.
- If this was the check before an upgrade: back to `platform-release`.

## Gotchas

- Applying the same manifest again does not run the drill again. The Job
  already exists and is complete. Only a new name does, which is what the
  recipe produces.
- Do not delete a failed drill Job to retry it, and do not give the Job a
  time to live. Flux would create it again and run it unasked. A fix to the
  verifier changes its script, so it arrives under a new name.
- The drill restores the newest copy only. It says nothing about the
  thirteen older ones beyond their checksums having been written.
- Each copy is encrypted with the PostgreSQL admin password as it was when
  the copy was taken. After a rotation the older copies still need the old
  password, which survives only in the history of
  `infrastructure/gitops/apps/postgresql/secret.enc.yaml`. A drill run
  before the first backup under the new password fails at the decrypt.
- The verifier's log holds database and role names from the replay. Give
  the operator the summary line; do not paste the log into a pull request
  or an issue.
- The copies are on rig0's own disk and the database is on strix. Losing
  both nodes loses everything. The `nas-backups` claim in `database` is
  mounted by nothing.
- The backup and the verifier use the same PostgreSQL image as the server.
  A dump tool older than the server refuses to dump it, so an upgrade of
  PostgreSQL moves the digest in
  `infrastructure/gitops/apps/postgres-backup/cronjob.yaml` in the same
  change. The verifier's image is changed by hand in the same pull request
  as the next drill, never on its own: a Job that exists cannot be edited.
- The two backup alerts need Prometheus running. When it is not, step 1
  is the only thing watching.
- The dump is taken at 02:00 UTC. What was written after it is not in it:
  up to a day of data is the accepted loss.

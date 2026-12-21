# When data has actually been lost

Read this when PostgreSQL's data is gone or damaged, or when a failed
upgrade has to be undone by restoring a backup.

**There is no rehearsed procedure for restoring over the live database.**
The drill proves that the newest copy restores into an empty, isolated
PostgreSQL. Nobody has restored a copy into the running one, and the
drill's script cannot be pointed at it. So this page is what to do first,
what is known, and where the unknowns are. The restore itself is designed
and run by the operator.

## First

1. Stop and tell the operator. Say what was observed, and when.
2. Change nothing. Do not delete the pod, the claim, the volume or a
   failed Job, and do not restart PostgreSQL to see whether it recovers.
   Each of those can destroy what a recovery would have used.
3. Find out whether a backup will run before anyone acts. The CronJob
   prunes to the 14 newest copies, and it dumps whatever the database holds
   at 02:00 UTC. A dump of a damaged database pushes a good copy out. The
   operator decides whether to suspend the CronJob; it is declared in
   `infrastructure/gitops/apps/postgres-backup/cronjob.yaml`, so that is a
   change through git.
4. Collect what can be read without changing anything:

   ```bash
   KUBECONFIG=/home/al/.kube/config kubectl get pod,pvc -n database -o wide
   KUBECONFIG=/home/al/.kube/config kubectl describe pod postgresql-0 -n database | tail -30
   KUBECONFIG=/home/al/.kube/config kubectl logs postgresql-0 -n database --tail=100
   KUBECONFIG=/home/al/.kube/config kubectl get volumes.longhorn.io -n longhorn-system
   ```

   Then steps 1 and 2 of the skill, for the list of copies and their dates.

## What is known

| Fact | Detail |
|---|---|
| Where the data is | Claim `data-postgresql-0`, a Longhorn volume with one replica, on strix. Longhorn takes no scheduled snapshots of it |
| Where the copies are | Claim `postgres-backup-rig0`, a retained local volume on rig0, under `/backups/postgresql` |
| What a copy is | `pg_dumpall --clean --if-exists` of the whole server, compressed, then encrypted with the admin password of the day. One file and one checksum file per night |
| How many | The 14 newest |
| How much is lost | Whatever was written after the copy's 02:00 UTC |
| What reads the database | Authentik, Keycloak, Temporal, the agent registry and the two PostgreSQL MCP servers. All of them are down or wrong while the database is |

## What is not known

- **How to replay a copy into the running server.** The dump begins by
  dropping every role it contains, `postgres` included. Replayed as
  `postgres`, with the replay set to stop on an error, it fails there. The
  drill gets round this with a throwaway superuser in a server it has just
  created. A real restore needs the same idea worked out for a server that
  is to be kept.
- **How long it takes.** The objective is two hours. The only measured
  figure is the drill's seven seconds in August 2026, on a much smaller
  database and with nothing to stop or start around it.
- **What each consumer does when its database goes back in time.**
  Authentik and Keycloak hold sessions and signing keys there, and Temporal
  holds running workflows. None has been tested against a restore.
- **Whether the volume on strix can be recovered instead.** With one
  replica and no snapshots, probably not, but look before deciding.

## Undoing an upgrade

Authentik does not support a downgrade, and a PostgreSQL major upgrade
rewrites the data directory. After either has started, reverting the commit
does not bring the old state back. The recovery those upgrades name is this
restore, which is the unrehearsed one above. Say so before the upgrade
starts, when deciding whether to go ahead, not after it has failed.

## Stop conditions

Stop, and do nothing further without the operator, when any of these holds:

- The copy to restore is not the one the operator named, or its checksum
  does not match.
- The admin password has been rotated since the copy was taken and the old
  value has not been recovered.
- rig0 or strix is NotReady, or under disk or memory pressure.
- A step would delete or overwrite a claim, a volume or a copy.
- Anything is about to write to the running database that is not the
  agreed restore.
- A credential, a password hash or dump contents appear in a log or in the
  conversation. That is also `secret-leak-response`.

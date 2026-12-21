# Image tags and chart versions

Read this when changing an image tag or a chart version.

## Who owns a tag

| Image | Owner | How it changes |
|---|---|---|
| A workload built in another repository (agents, the gateway's services, platform images) | The workstream that builds it | Through that workstream's release, never a hand edit here |
| A cluster service, an add-on, a third-party chart | This repository | A pull request here, usually opened by Renovate |
| `vllm/vllm-openai` | This repository, through the inference-release skill | Benchmark before and after; never a plain bump |

Renovate opens a pull request for each chart, image, GitHub Action and
Python dependency update and merges nothing itself.
`docs/infrastructure/operations/renovate.md` describes what it watches.

## Any version change

1. Record the old version in the commit message.
2. Confirm the new tag exists in its registry and is built for the node it
   will run on. sparky is `aarch64`; the other nodes are `amd64`.
3. Pin to a digest, a specific version tag or a CI sha tag. Never `latest` and never a
   bare `vX.Y` that moves, with the one exception below.
4. Read the release notes between the two versions for a changed default, a
   removed flag or a migration.
5. For a chart, the preview in the skill's step 4 shows the HelmRelease
   change only. What the chart then changes in the cluster is seen after
   Flux applies it, so watch the HelmRelease and the pods it owns.

## Bitnami images

Bitnami no longer publishes versioned tags on docker.io; only `latest`
resolves, and the charts still default to versioned tags. Every Bitnami
HelmRelease here (PostgreSQL, Redis and the PostgreSQL exporter) sets
`tag: "latest"` explicitly. Keep that override. Removing it as tidying
produces `ImagePullBackOff` on the next upgrade.

## vLLM images on sparky

A tag that exists is not a tag that runs. sparky is a GB10: `aarch64`,
sm_121, CUDA 13.

- The tag must be an `aarch64` build with the CUDA variant that matches the
  node's driver. `v0.30.0-aarch64-cu129` could not start there: torch built
  for cu130 beside torchvision built for cu129, and `vllm` died on import
  with `torchvision::nms does not exist`. `v0.30.0-aarch64` (cu130) is the
  tag that works.
- Check every candidate image, flag, flag value and optional package on the
  node before it reaches a manifest:

  ```bash
  just inference-preflight <image> [--module <pkg>] [--flag --<flag>=<value>]
  ```

  This also pulls the image onto the node, so neither the rollout nor a
  rollback waits for a multi-gigabyte pull.
- Upstream documentation describing a flag is not evidence that the flag
  exists in this build. Only the preflight is.
- Renovate is configured never to propose a change of the suffix, only of
  the version in front of it. Run the preflight on its pull request before
  approving.

A vLLM image change then follows the inference-release skill, not a plain
merge.

## After the merge

`KUBECONFIG=/home/al/.kube/config kubectl rollout status deployment/<name> -n <namespace> --timeout=10m`
and, for a chart, `KUBECONFIG=/home/al/.kube/config flux get helmreleases -n <namespace>`.
A rollback is a revert of the commit.

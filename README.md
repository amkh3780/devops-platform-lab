# DevOps Platform Lab

[![Static validation](https://github.com/amkh3780/devops-platform-lab/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/amkh3780/devops-platform-lab/actions/workflows/validate.yml)

A verified GitOps portfolio lab: real public Git → Argo CD → hardened Kubernetes workload, with policy checks, drift self-heal, version promotion and a genuine Git revert.

**[Actual screenshots and reports](docs/evidence/README.md)** · **[Successful hosted acceptance](https://github.com/amkh3780/devops-platform-lab/actions/runs/47636550428)** · [Architecture and access boundaries](docs/architecture.md)

![Actual Argo CD deployment from public Git](docs/evidence/live-branch/v2-argo.png)

## What the experiment proves

- Argo CD fetches real public commits and independently creates a Kustomize-rendered workload; the harness applies only the platform and Application.
- HTTP version and observed Git SHA agree for `v1 → v2 → real git revert → v1`.
- A deliberately observed manual `replicas=1→2` change is repaired by the controller to `1` with the source SHA unchanged.
- Runtime Kubernetes RBAC, Pod Security, AppProject and read-only viewer denial tests pass independently of static policy checks.
- Original UI/page captures, bounded JSON evidence and verified cleanup are published only after a successful run. A separate successful live-branch run proves automatic detection of normal Git pushes.

This is a disposable single-node, non-HA functional lab using synthetic data. It does not claim production availability, capacity, zero downtime or network isolation.

## Tools with a concrete role

| Tool | Purpose |
| --- | --- |
| Argo CD 3.6.4 | Actual public-Git reconciliation, self-heal and UI evidence |
| Kubernetes 1.34.11 / Kind 0.33.0 | Real disposable control plane and workload execution |
| Kustomize | Content-hashed ConfigMaps trigger matching release rollouts |
| OPA / Conftest 0.71.1 | Fail-closed whole-render policy and 82 negative mutation cases |
| kubeconform 0.8.0 | Strict hash-pinned workload schema validation |
| Pod Security Admission | Server-side rejection of privileged Pods in the workload namespace |
| Gitleaks 8.30.1 + path gates | Current tree and every introduced commit scanned; deleted secrets cannot evade history checks |
| Playwright 1.58.2 | Actual TLS UI assertions and original screenshots; independently verified browser cleanup |
| GitHub Actions | Read-only ephemeral runner, pinned action commits, required CI and allowlisted successful artifacts |

Cluster/security binaries, deployment images and upstream manifests have reviewed checksum/digest pins in [versions.lock.json](versions.lock.json) and [bootstrap sources](bootstrap/sources.lock.json). The hosted OS and language patch releases are runner-managed; this is not a bit-for-bit host reproducibility claim.

## Reproduce

The default repeatable experiment needs no repository secrets, GitHub write token or package publication:

```sh
gh workflow run rehearsal.yml --repo amkh3780/devops-platform-lab --ref main -f mode=immutable-replay
```

[Local requirements, exact commands and experiment semantics](tools/rehearsal/README.md) · [Policy gates and negative tests](policy/README.md) · [Issue-first branch/PR workflow](CONTRIBUTING.md).

The coordinated live-branch mode requires author-managed A→B→C pushes and an initial branch at A; it is not an unattended replay button. The historical live branch is now retained at C. The immutable mode is the repeatable read-only acceptance path.

## Security and delivery

The controller has write access only to Deployment/Service/ConfigMap in `version-demo`; its Argo namespace configuration permissions are separate. The project allows one exact repository/destination and the same three workload kinds. Pod Security is restricted, workloads are nonroot/read-only with no token automount, and the synthetic UI is exact-app get-only on loopback with TLS and admin disabled.

Private kubeconfig, TLS keys, raw output, browser process identities and trust/profile databases live in an ignored mode0700 runtime directory. Cleanup targets only the generated cluster and verified owned processes. Global contexts, trust stores and other Docker resources are not modified. [Boundary details](docs/architecture.md).

`main` requires PRs and passing validation; force pushes/deletion are disabled. GitHub Secret Scanning and Push Protection are enabled. Commits retain actual author/committer dates. See the [merged foundation PR](https://github.com/amkh3780/devops-platform-lab/pull/6) and [runtime acceptance PR](https://github.com/amkh3780/devops-platform-lab/pull/7).

## Related work and next profiles

[Ticketing DevOps Lab](https://github.com/amkh3780/Ticketing-DevOps-Lab/tree/master/docs/evidence/real-auth) contains the separate real Auth/MongoDB failure, recovery, backup/restore and Grafana evidence. This repository owns the platform experiment and links that work instead of copying unrelated project ownership.

[Observability Incident Lab](https://github.com/amkh3780/observability-incident-lab) is the independent ELK and Sentry companion repository tracked in [issue #5](https://github.com/amkh3780/devops-platform-lab/issues/5). Its own issue branches, security gates and disposable rehearsals keep log investigation and error triage separate from this GitOps experiment. Consult that repository’s original evidence and workflow results for the exact validated scope.

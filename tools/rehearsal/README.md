# Real GitOps acceptance

The harness creates one uniquely named disposable Linux/x86_64 Kind cluster. It installs Argo CD using the hash-locked upstream namespace manifest, separately installs the official CRDs, and applies explicit namespace-scoped permissions. It never submits the managed application manifests with kubectl: Argo CD fetches them from the public Git repository and renders Kustomize.

## Requirements

Use a disposable host with Docker (local Unix socket), >=2 CPUs, >=4.5 GB available RAM, >=12 GiB free disk, Python 3.12, Node22, OpenSSL and `certutil` (Ubuntu package `libnss3-tools`). These are measured preflight bounds for the small lab, not production sizing. Docker Hub, GitHub and Quay access is required. The hosted workflow provisions its own ephemeral runner. No repository secrets or GitHub write permissions are needed by the workflow.

```sh
python3 tools/install.py kind kubectl
python3 -m pip install --require-hashes -r tools/security/requirements.txt
npm ci --ignore-scripts --no-audit --no-fund --prefix tools/rehearsal
PLAYWRIGHT_BROWSERS_PATH="$PWD/build/browsers" npm exec --prefix tools/rehearsal -- playwright install --with-deps chromium
PLAYWRIGHT_BROWSERS_PATH="$PWD/build/browsers" python3 tools/rehearsal/run.py
```

The runtime, TLS private key, private kubeconfig and raw tool output stay in an ignored mode0700 directory and are removed in `finally`. UI TLS uses a fresh SAN certificate trusted only in the temporary browser HOME NSS database and Python SSL context. No global kubeconfig, default context, certificate trust store or Docker configuration is changed. All forwards bind explicitly to 127.0.0.1. Cleanup deletes only the exact generated cluster and owned subprocesses; it never prunes the operator's Docker resources.

## Two different proofs

- **Immutable replay:** `scenarios/revisions.json` identifies public commits A(v1), B(v2), C(actual `git revert B`, restoring v1). The read-only workflow verifies ancestry and A/C app subtree equality, selects these immutable Application source revisions, then waits for actual Argo reconciliation, healthy runtime image IDs and HTTP version responses. It proves real Git-backed deployments and revert replay; it does not claim branch polling.
- **Live branch:** `--mode live-branch` keeps targetRevision fixed at the explicit `demo/live-gitops` branch throughout. The author advances the real branch A→B→C using normal reviewed Git pushes. The workflow never writes GitHub. `self-healed.ready` is the signal to promote B; `v2.ready` is the signal to advance C. The workflow exposes these as completed steps for outside coordination. Missing author pushes cause bounded failure, not fabricated results.

In both modes the harness patches replicas1→2, checks the API response really showed2, and waits for Argo to restore1 with the source SHA unchanged. It does not repair replicas itself. The summary records the observed convergence duration, not continuous request availability. A transient drift screenshot is intentionally not claimed; self-heal may complete before a browser capture.

## Security assertions and publication

Actual Kubernetes impersonation checks test controller access to its workload namespace and denial for Secrets, Roles and another namespace. Pod Security Admission rejects a privileged test Pod in server dry-run. Negative Argo applications prove repository, namespace and direct Pod kind denials. Anonymous UI is synthetic, loopback and exact-application get-only; sync/delete/log APIs must return403. The builtin administrator is disabled and the initial bootstrap admin Secret is absent before capture.

Only eight original screenshots and a closed-schema `summary.json` are uploaded after all assertions and cleanup pass. Raw logs, rendered platform TLS Secret, config files, browser storage and runtime archives are never artifacts. Screenshots are evidence of the UI at capture time; this lab does not establish HA, zero downtime, network isolation or production capacity. Kind's default kindnet does not enforce NetworkPolicy.

The denied-kind runtime fixture uses a direct Pod, which is already visible for child health observation but forbidden by the unchanged AppProject whitelist. Roles stay excluded from the controller settings and denied by Kubernetes RBAC; an excluded resource warning must not be misreported as an AppProject denial.

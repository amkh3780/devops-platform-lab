# Platform boundaries

This is a non-HA, single-node functional lab. The bootstrap process is privileged only inside its uniquely owned disposable Kind cluster; the delivery controller is restricted independently of the Git project policy.

| Tool | Purpose | Boundary |
| --- | --- | --- |
| Kind / Kubernetes | Disposable real API server, scheduler and workload execution | Unique generated name, explicit private kubeconfig/context, loopback API |
| Kustomize | Derive the Deployment's ConfigMap hash from release content | No environment substitution or secret-bearing generated files |
| Argo CD | Fetch public Git and reconcile desired vs live state | Namespace installation, narrow controller Role, exact AppProject |
| OPA / Conftest | Reject unsafe desired-state changes in CI | Whole-render rules plus negative mutations; not a runtime admission controller |
| kubeconform | Validate the rendered native Kubernetes schemas | Strict, hash-pinned schema files; no skipped kinds |
| Pod Security Admission | Deny privileged workloads when submitted to Kubernetes | `restricted` policy pinned to Kubernetes1.34 in the workload namespace |
| Gitleaks + path policy | Check current publication and every introduced commit | No repository allowlist/inline bypass; no findings in artifacts |
| Playwright | Assert actual TLS UI and capture original screenshot pairs | Temporary trusted-certificate HOME, anonymous exact-app read-only view |
| GitHub Actions | Reproduce and attest assertions on an ephemeral host | Full action SHA pins, contents-read token, successful allowlist artifacts only |

## Controller and viewer

Only the application controller can write Deployment, Service and ConfigMap resources in `version-demo`. It can observe their Pods, ReplicaSets and endpoints, but cannot create or read workload Secrets, create Roles, or deploy into another namespace. The Argo API server has a separate read-only observer Role in that namespace. The official namespaced installation still needs access to Argo's own configuration Secrets inside `argocd`; denying workload Secrets does not mean denying Argo's own configuration.

The `portfolio` AppProject accepts exactly this public repository, the in-cluster destination and the `version-demo` namespace. Only three native workload kinds can be synchronized. These project rules do not replace Kubernetes RBAC or Pod Security Admission. Actual runtime tests exercise each boundary independently.

The built-in administrator is disabled before exposing the UI and the initial admin Secret is absent. Anonymous viewing is intentionally limited to `applications,get` for `portfolio/version-demo` and explicit loopback access. The workflow tests sync/delete/log APIs return403. This synthetic capture configuration is not an internet-facing authentication template.

## Git and state

The harness applies platform configuration and the Argo Application, never the application's Deployment/Service/ConfigMap. Argo fetches the actual public repository without Git credentials and renders the app itself. Kustomize changes the ConfigMap name when `version=v1` becomes `version=v2`; the Deployment references that hash, causing a rollout. A real Git revert returns to the original app subtree.

The replay scenario selects immutable public commits. The live-branch scenario keeps the Application revision fixed at `demo/live-gitops`; normal author pushes move that real branch only after the previous release has been observed. Neither workflow has a GitHub write token. These two forms of evidence are labelled separately.

Self-heal is observed after a single deliberate replicas1→2 API patch. The returned object must initially show2, then Argo must restore1 with the source SHA unchanged. The harness does not restore replicas itself. The recorded duration includes observation overhead and is not an availability or outage measurement.

## Runtime and evidence

TLS keys, kubeconfig, rendered TLS Secret, raw commands output and browser trust database stay under an ignored private mode0700 directory. Kubernetes calls always name the private kubeconfig, unique context and namespace. Port-forwards bind to127.0.0.1, allocate free ports, and must prove their own process remains alive and reports readiness. No existing local service can satisfy a missing forward.

Cleanup attempts independently stop owned subprocesses, delete only the exact generated cluster, verify no labelled node remains, remove runtime secrets, and compare the original global kubeconfig fingerprint. Failure/cancellation cannot publish a success report. Live workflow PID termination checks both kernel process starttime and the expected runner command before sending a signal. Chromium is tracked independently through launchServer's actual detached PID/starttime and a unique owner marker; group termination requires matching ownership, and process-group absence is checked before private runtime removal.

The public report has a closed schema with exact phase→Git SHA/version relationships. It contains bounded timings, actual image IDs, assertion booleans, original PNG dimensions/hashes and verified cleanup. It excludes arbitrary resource JSON, raw logs, credentials and machine filesystem paths. Human review of original screenshots remains necessary before committing evidence.

Kind's default kindnet does not enforce NetworkPolicy. This lab therefore makes no network-isolation, HA, zero-downtime, continuous-availability, production-scale or production-security certification claim. ELK and Sentry require separate resource/privacy acceptance and remain a tracked future profile.

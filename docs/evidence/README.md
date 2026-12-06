# Real GitOps evidence

Actual Argo CD 3.6.4 and workload captures from a disposable Kubernetes 1.34.11 / Kind 0.33.0 runner on 2026-12-06. These are original browser screenshots, not generated dashboards. The test deploys from the real public Git repository; the harness never applies the workload manifests.

## Live watched Git branch — passed

[Successful hosted live run](https://github.com/amkh3780/devops-platform-lab/actions/runs/47636872325) · [original report](live-branch/summary.json) · [author push receipts](live-branch/pushes.json) · harness commit `247d083c22ea5cb99a38525831beea3d30878d2e`.

The Application watched the same `demo/live-gitops` branch throughout. After v1/self-heal was observed, the author normally pushed the already published v2 commit; after v2 was observed, the author pushed its real revert. No force push, workload apply, Application revision change or CI write token was used. The screenshots display that same branch with the independently observed changing source SHA.

| Phase | Observed SHA | HTTP version | Original Argo UI | Original workload |
| --- | --- | --- | --- | --- |
| Initial branch release | `bc72c5b` | v1 | [UI](live-branch/v1-argo.png) | [Page](live-branch/v1-workload.png) |
| Controller self-healed | `bc72c5b` unchanged | v1 | [UI](live-branch/self-healed-argo.png) | [Page](live-branch/self-healed-workload.png) |
| Author pushed v2 | `0caabb8` | v2 | [UI](live-branch/v2-argo.png) | [Page](live-branch/v2-workload.png) |
| Author pushed Git revert | `93e9475` | v1 | [UI](live-branch/reverted-argo.png) | [Page](live-branch/reverted-workload.png) |

![Same watched branch reconciled to v2](live-branch/v2-argo.png)

All security and cleanup assertions passed on the latest reviewed runtime source. Observed replica self-heal took 0.690s. Phase elapsed times include waiting for the author to push, controller observation and browser capture; they are not pure Git polling or availability latency. The historical branch is retained at C after completion; the immutable mode below is the repeatable read-only acceptance path.

## Immutable Git replay — passed

[Successful hosted run](https://github.com/amkh3780/devops-platform-lab/actions/runs/47636550428) · [original report](immutable-replay/summary.json) · harness commit `ff3b2afa8f9c897d3ec39c557a81816c2841dd45`.

| Phase | Observed public Git SHA | HTTP version | Original Argo UI | Original workload |
| --- | --- | --- | --- | --- |
| Initial release | `bc72c5b` | v1 | [UI](immutable-replay/v1-argo.png) | [Page](immutable-replay/v1-workload.png) |
| After self-heal | `bc72c5b` unchanged | v1 | [UI](immutable-replay/self-healed-argo.png) | [Page](immutable-replay/self-healed-workload.png) |
| Promoted release | `0caabb8` | v2 | [UI](immutable-replay/v2-argo.png) | [Page](immutable-replay/v2-workload.png) |
| Real Git revert | `93e9475` | v1 | [UI](immutable-replay/reverted-argo.png) | [Page](immutable-replay/reverted-workload.png) |

![Real Argo CD v2 source revision and healthy resources](immutable-replay/v2-argo.png)

The controller repaired a deliberately observed `replicas=2` state back to the Git-declared `1`; the source SHA stayed unchanged. The observed self-heal duration was0.719s in this one small experiment, including API polling overhead. It is not a continuous-availability, production-performance or SLO measurement. There is no claimed transient OutOfSync screenshot; the post-repair screenshot is paired with the explicit API assertions.

All nine security/history checks passed: public commit ancestry/revert content, disabled admin, verified TLS, real controller RBAC, Pod Security denial, project repository/namespace/direct-Pod denial and viewer mutation/log denial. Cluster removal, independent browser-group absence, private runtime removal and unchanged global kubeconfig were verified before artifact upload.

The replay changes Application targetRevision among immutable commits; it does not prove automatic detection of a moving branch. The separate live-branch experiment above proves detection of normal author pushes without changing the watched revision.

## Provenance and limits

Each report records actual UTC capture timestamps, expected/observed full Git SHA, runtime image digest, version, desired replica count, controller health/sync/operation and original PNG SHA256/dimensions. The v1 workload page is intentionally identical at initial, healed and reverted stages; identical hashes are expected. Every Argo screenshot is a separate capture with its actual source/sync state.

The controlled UI displays public Git author/commit metadata. No authenticated admin session, private environment, kubeconfig, TLS key, token, Secret panel, raw resource dump or raw tool log is published. Artifact contents were hash-checked and screenshots inspected before this gallery was committed.

The lab uses one disposable node and non-HA Argo. Screenshots prove displayed state at capture time; the JSON/API/HTTP assertions establish the scenario. It does not establish zero downtime, HA, enforced network isolation or production capacity. Kind's default kindnet does not enforce NetworkPolicy. ELK/Sentry are separate future profiles, not completed tools in this gallery.

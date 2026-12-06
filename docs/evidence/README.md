# Real GitOps evidence

Actual Argo CD3.6.4 and workload captures from a disposable Kubernetes1.34.11/Kind0.33.0 runner on2026-12-06. These are original browser screenshots, not generated dashboards. The test deploys from the real public Git repository; the harness never applies the workload manifests.

## Immutable Git replay — passed

[Successful hosted run](https://github.com/amkh3780/devops-platform-lab/actions/runs/47636550428) · [original report](immutable-replay/summary.json) · harness commit `ff3b2afa8f9c897d3ec39c557a81816c2841dd45`.

| Phase | Observed public Git SHA | HTTP version | Original Argo UI | Original workload |
| --- | --- | --- | --- | --- |
| Initial release | `bc72c5b` | v1 | [UI](immutable-replay/v1-argo.png) | [Page](immutable-replay/v1-workload.png) |
| After self-heal | `bc72c5b` unchanged | v1 | [UI](immutable-replay/self-healed-argo.png) | [Page](immutable-replay/self-healed-workload.png) |
| Promoted release | `0caabb8` | v2 | [UI](immutable-replay/v2-argo.png) | [Page](immutable-replay/v2-workload.png) |
| Real Git revert | `93e9475` | v1 | [UI](immutable-replay/reverted-argo.png) | [Page](immutable-replay/reverted-workload.png) |

![Real Argo CD v2 source revision and healthy resources](immutable-replay/v2-argo.png)

The controller repaired a deliberately observed replicas2 state back to the Git-declared1; the source SHA stayed unchanged. The observed self-heal duration was0.719s in this one small experiment, including API polling overhead. It is not a continuous-availability, production-performance or SLO measurement. There is no claimed transient OutOfSync screenshot; the post-repair screenshot is paired with the explicit API assertions.

All nine security/history checks passed: public commit ancestry/revert content, disabled admin, verified TLS, real controller RBAC, Pod Security denial, project repository/namespace/direct-Pod denial and viewer mutation/log denial. Cluster removal, independent browser-group absence, private runtime removal and unchanged global kubeconfig were verified before artifact upload.

The replay changes Application targetRevision among immutable commits; it does not prove automatic detection of a moving branch. A separate coordinated live-branch experiment is being verified before its evidence is published.

## Provenance and limits

Each report records actual UTC capture timestamps, expected/observed full Git SHA, runtime image digest, version, desired replica count, controller health/sync/operation and original PNG SHA256/dimensions. The v1 workload page is intentionally identical at initial, healed and reverted stages; identical hashes are expected. Every Argo screenshot is a separate capture with its actual source/sync state.

The controlled UI displays public Git author/commit metadata. No authenticated admin session, private environment, kubeconfig, TLS key, token, Secret panel, raw resource dump or raw tool log is published. Artifact contents were hash-checked and screenshots inspected before this gallery was committed.

The lab uses one disposable node and non-HA Argo. Screenshots prove displayed state at capture time; the JSON/API/HTTP assertions establish the scenario. It does not establish zero downtime, HA, enforced network isolation or production capacity. Kind's default kindnet does not enforce NetworkPolicy. ELK/Sentry are separate future profiles, not completed tools in this gallery.

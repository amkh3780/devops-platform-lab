# Desired-state policy gate

Run `python3 tools/install.py`, install the hashed Python requirements documented
in `tools/security/requirements.txt`, then run:

```sh
python3 tools/validate.py
python3 -m unittest discover -s tests -p 'test_policy*.py'
```

The validator renders the real Kustomize workload, checks all three resources
against strict Kubernetes 1.34.11 schemas, then evaluates the complete render
against Conftest's embedded OPA/Rego policy. A separate policy checks the exact
AppProject and Application boundaries. A third policy evaluates the bootstrap
renderer’s public namespace/Role/RoleBinding subset (six objects), including
restricted Pod Security labels and no Secret/Pod-write/RBAC/cluster permissions.
Runtime TLS Secrets are never passed to this static report. There is no separate
OPA server to run.
No cluster access or kubeconfig is needed for these static checks.

Schema downloads are pinned to a registry commit and individual SHA-256 digests
in `schemas.lock.json`. The ignored `build/policy-schemas/` cache is verified
on every use. `--offline` requires a populated cache; there is no mutable default
registry fallback or `ignore-missing-schemas`. Unknown kinds fail closed. These
three schemas cover the rendered workload only; the Argo custom resources are
checked by specific Rego rules here and their installed CRDs in the runtime
rehearsal, not by pretending Kubernetes core schemas include Argo CRDs.

The negative tests exercise the real policy and schema executables. They remove
or mutate safeguards including nonroot identity, token automount, capability
drops, readonly filesystem, immutable image references, resource limits, HTTP
probes, ConfigMap-only volumes, Service exposure, and project repo/destination/
resource allowlists. They also exercise missing objects, an injected sidecar,
init container, Secret, unknown schema kind and unknown schema fields. Stable
rule IDs identify which gate rejected each mutation.

This policy intentionally permits only this small synthetic HTTP application.
The resource ceilings (500m CPU / 128Mi per container) are lab bounds, not sizing
recommendations. The version payload and server code are synthetic, public data;
secret detection is an independent security gate. Passing policy validates the
Git desired state. It does **not** make Conftest a cluster admission controller,
prove controller RBAC, prevent a user bypassing this script, establish production
security, or demonstrate runtime reconciliation. The owned-cluster rehearsal
must verify those relevant runtime boundaries separately. The AppProject permits
only Deployment, Service and ConfigMap creation: read-only observation of child
Pods, ReplicaSets and Endpoints belongs to controller Role permissions, not this
project's create allowlist.

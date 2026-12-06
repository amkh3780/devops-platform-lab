# Restricted disposable Argo CD bootstrap

`render.py` only reads checksum-verified public upstream sources and local runtime
TLS files, then writes mode-0600 manifests into a mode-0700 runtime directory. It
does not download, contact Kubernetes, apply the demo workload or print keys.
It requires PyYAML from the rehearsal's pinned toolchain.

```sh
python3 bootstrap/render.py --manifest /private/runtime/namespace-install.yaml \
  --crds /private/runtime/install.yaml --tls-cert /private/runtime/tls.crt \
  --tls-key /private/runtime/tls.key --output-dir /private/runtime/bootstrap
```

The caller downloads the two exact URLs in `sources.lock.json`. The `crds` source
is the full official install bundle, from which only the three CRDs are selected.
None of its broad cluster RBAC is used. Apply `namespaces.yaml` first, then CRDs
with server-side apply and wait for establishment, then platform and workload
access. Application and AppProject manifests are separate under `gitops/`.
The harness must always supply its private kubeconfig, owned context and namespace.

`platform.yaml` includes a fresh private TLS key and is **never a publication
artifact**. The caller must generate a fresh certificate with SANs matching its
loopback URL, trust that certificate only within the capture process/profile,
verify HTTPS without disabling certificate validation, and remove all runtime
files after the experiment. Server TLS remains enabled. Admin is disabled before
startup; the caller checks/removes any initial-admin Secret before port-forwarding.
The anonymous default role grants only `applications,get` for
`portfolio/version-demo`; it grants no sync, mutation, logs or exec access.

This derives the official namespace installation, removing unused Dex,
ApplicationSet and notification components. Controller writes in `version-demo`
are limited to Deployments, Services and ConfigMaps. Pods, ReplicaSets and network
endpoint objects are read-only for health/tree visibility. The server has a
separate read-only observer Role. The controller's upstream control-plane Role
still reads Argo's own Secrets inside `argocd`; this is not a claim that the
controller has no secret access anywhere. Local registration restricts cache
watches to `version-demo` and uses existing in-cluster service-account identity,
without generating a static cluster token or requiring Git credentials.

The workload namespace enforces Kubernetes Pod Security `restricted` at v1.34.
This rejects unsafe **Pods**; it is not an admission rule preventing creation of
every unsafe Deployment template. Repository policy separately checks Deployment
templates. AppProject kind restrictions alone cannot deny privileged pod fields.
Workload RBAC does not grant Secret API access, but Deployment-write permission
is not a universal secret-isolation boundary; no operator secret belongs in this
synthetic namespace. Kind's default CNI does not enforce the upstream network
policies, so the lab makes no network-isolation claim.

Argo CD v3.6.4 and Kubernetes v1.34 are in the official tested-version matrix.
Argo's image is digest-pinned; Redis uses an official compatible 8.10.4 patch
instead of the upstream manifest's 8.10.1. Registry pull and runtime compatibility
still have to pass the real rehearsal. Sources and image-provenance records are
linked in the lock file; no `stable` or `latest` source is fetched by this renderer.

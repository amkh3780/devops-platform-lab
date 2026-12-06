#!/usr/bin/env python3
"""Render a pinned namespaced Argo CD lab. Never invokes kubectl or downloads files."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import yaml

HERE = Path(__file__).resolve().parent
ARGO_NAMESPACE = 'argocd'
WORKLOAD_NAMESPACE = 'version-demo'
CRD_NAMES = {'applications.argoproj.io', 'appprojects.argoproj.io', 'applicationsets.argoproj.io'}


def verified_documents(path, expected):
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('Upstream source checksum mismatch')
    return [document for document in yaml.safe_load_all(raw) if document]


def object_(kind, name, spec=None, namespace=ARGO_NAMESPACE, api='v1'):
    result = {'apiVersion': api, 'kind': kind, 'metadata': {'name': name}}
    if namespace:
        result['metadata']['namespace'] = namespace
    if spec:
        result.update(spec)
    return result


def namespace_documents():
    argo = object_('Namespace', ARGO_NAMESPACE, namespace=None)
    workload = object_('Namespace', WORKLOAD_NAMESPACE, namespace=None)
    workload['metadata']['labels'] = {
        'pod-security.kubernetes.io/enforce': 'restricted',
        'pod-security.kubernetes.io/enforce-version': 'v1.34',
        'pod-security.kubernetes.io/audit': 'restricted',
        'pod-security.kubernetes.io/audit-version': 'v1.34',
        'pod-security.kubernetes.io/warn': 'restricted',
        'pod-security.kubernetes.io/warn-version': 'v1.34',
    }
    return [argo, workload]


def workload_access():
    readonly = [
        {'apiGroups': [''], 'resources': ['services', 'configmaps', 'pods', 'endpoints'], 'verbs': ['get', 'list', 'watch']},
        {'apiGroups': ['apps'], 'resources': ['deployments', 'replicasets'], 'verbs': ['get', 'list', 'watch']},
        {'apiGroups': ['discovery.k8s.io'], 'resources': ['endpointslices'], 'verbs': ['get', 'list', 'watch']},
    ]
    writes = [
        {'apiGroups': [''], 'resources': ['services', 'configmaps'], 'verbs': ['create', 'update', 'patch', 'delete']},
        {'apiGroups': ['apps'], 'resources': ['deployments'], 'verbs': ['create', 'update', 'patch', 'delete']},
    ]
    result = []
    for name, account, rules in [
        ('argocd-workload-controller', 'argocd-application-controller', readonly + writes),
        ('argocd-workload-observer', 'argocd-server', readonly),
    ]:
        result.append(object_('Role', name, {'rules': rules}, WORKLOAD_NAMESPACE, 'rbac.authorization.k8s.io/v1'))
        result.append(object_('RoleBinding', name, {
            'roleRef': {'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'Role', 'name': name},
            'subjects': [{'kind': 'ServiceAccount', 'name': account, 'namespace': ARGO_NAMESPACE}],
        }, WORKLOAD_NAMESPACE, 'rbac.authorization.k8s.io/v1'))
    return result


def render_platform(upstream, lock, certificate, private_key):
    result = []
    removed = ('argocd-dex', 'argocd-applicationset', 'argocd-notifications')
    resources = {
        'argocd-application-controller': {'requests': {'cpu': '100m', 'memory': '256Mi'}, 'limits': {'cpu': '1', 'memory': '768Mi'}},
        'argocd-repo-server': {'requests': {'cpu': '100m', 'memory': '128Mi'}, 'limits': {'cpu': '500m', 'memory': '512Mi'}},
        'argocd-server': {'requests': {'cpu': '50m', 'memory': '64Mi'}, 'limits': {'cpu': '500m', 'memory': '256Mi'}},
        'argocd-redis': {'requests': {'cpu': '25m', 'memory': '32Mi'}, 'limits': {'cpu': '250m', 'memory': '128Mi'}},
    }
    for item in upstream:
        kind, name = item['kind'], item['metadata']['name']
        if name.startswith(removed):
            continue
        if kind in {'CustomResourceDefinition', 'ClusterRole', 'ClusterRoleBinding', 'Namespace'}:
            raise ValueError('Unexpected cluster-scoped object in namespace installation')
        item['metadata']['namespace'] = ARGO_NAMESPACE
        if kind == 'RoleBinding':
            for subject in item.get('subjects', []):
                if subject.get('kind') == 'ServiceAccount':
                    subject['namespace'] = ARGO_NAMESPACE
        if kind in {'Deployment', 'StatefulSet'}:
            pod = item['spec']['template']['spec']
            item['spec']['replicas'] = 1
            for container in pod['containers'] + pod.get('initContainers', []):
                image = container['image']
                if image.startswith('quay.io/argoproj/argocd:'):
                    container['image'] = lock['images']['argocd']
                elif image.startswith('public.ecr.aws/docker/library/redis:'):
                    container['image'] = lock['images']['redis']
                else:
                    raise ValueError('Unrecognized upstream container image')
                container['imagePullPolicy'] = 'IfNotPresent'
                container['resources'] = resources[name] if container in pod['containers'] else {
                    'requests': {'cpu': '25m', 'memory': '32Mi'}, 'limits': {'cpu': '250m', 'memory': '128Mi'}}
        if kind == 'ConfigMap' and name == 'argocd-cm':
            item['data'] = {
                'admin.enabled': 'false',
                'users.anonymous.enabled': 'true',
                'exec.enabled': 'false',
                'resource.respectRBAC': 'normal',
                'timeout.reconciliation': '15s',
                'timeout.reconciliation.jitter': '0s',
                'resource.inclusions': yaml.safe_dump([
                    {'apiGroups': [''], 'kinds': ['ConfigMap', 'Service', 'Pod', 'Endpoints'], 'clusters': ['https://kubernetes.default.svc']},
                    {'apiGroups': ['apps'], 'kinds': ['Deployment', 'ReplicaSet'], 'clusters': ['https://kubernetes.default.svc']},
                    {'apiGroups': ['discovery.k8s.io'], 'kinds': ['EndpointSlice'], 'clusters': ['https://kubernetes.default.svc']},
                ]),
            }
        if kind == 'ConfigMap' and name == 'argocd-rbac-cm':
            item['data'] = {
                'policy.default': 'role:lab-viewer',
                'policy.matchMode': 'glob',
                'policy.csv': 'p, role:lab-viewer, applications, get, portfolio/version-demo, allow\n',
            }
        if kind == 'ConfigMap' and name == 'argocd-cmd-params-cm':
            item.setdefault('data', {})['server.insecure'] = 'false'
        if kind == 'Service' and name == 'argocd-server':
            item['spec']['type'] = 'ClusterIP'
        result.append(item)
    result.extend([
        object_('Secret', 'argocd-server-tls', {
            'type': 'kubernetes.io/tls',
            'data': {'tls.crt': base64.b64encode(certificate).decode(), 'tls.key': base64.b64encode(private_key).decode()},
        }),
        # With the exact in-cluster URL and empty credentials, official Argo CD
        # uses each component's mounted in-cluster SA; no long-lived token exists.
        object_('Secret', 'local-workload-cluster', {
            'metadata': {'name': 'local-workload-cluster', 'namespace': ARGO_NAMESPACE,
                         'labels': {'argocd.argoproj.io/secret-type': 'cluster'}},
            'type': 'Opaque',
            'stringData': {'name': 'in-cluster', 'server': 'https://kubernetes.default.svc',
                           'namespaces': WORKLOAD_NAMESPACE, 'clusterResources': 'false', 'config': '{}'},
        }),
        object_('AppProject', 'default', {'spec': {
            'sourceRepos': [], 'destinations': [], 'sourceNamespaces': [],
            'clusterResourceWhitelist': [], 'namespaceResourceBlacklist': [{'group': '*', 'kind': '*'}],
        }}, api='argoproj.io/v1alpha1'),
    ])
    return result


def write_private(directory, name, documents):
    target = directory / name
    # O_EXCL prevents overwriting or following a pre-existing runtime symlink.
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        yaml.safe_dump_all(documents, stream, sort_keys=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--crds', required=True, type=Path, help='Pinned upstream full install source; only CRDs are selected')
    parser.add_argument('--tls-cert', required=True, type=Path)
    parser.add_argument('--tls-key', required=True, type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    args = parser.parse_args()
    lock = json.loads((HERE / 'sources.lock.json').read_text())
    upstream = verified_documents(args.manifest, lock['namespaceInstall']['sha256'])
    full_install = verified_documents(args.crds, lock['crds']['sha256'])
    crds = [item for item in full_install if item['kind'] == 'CustomResourceDefinition']
    if {item['metadata']['name'] for item in crds} != CRD_NAMES or len(crds) != 3:
        raise ValueError('Unexpected Argo CD CRD set')
    platform = render_platform(upstream, lock, args.tls_cert.read_bytes(), args.tls_key.read_bytes())
    args.output_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.output_dir.is_symlink():
        raise ValueError('Runtime output directory cannot be a symlink')
    os.chmod(args.output_dir, 0o700)
    for name, documents in [('namespaces.yaml', namespace_documents()), ('crds.yaml', crds),
                            ('platform.yaml', platform), ('workload-access.yaml', workload_access())]:
        write_private(args.output_dir, name, documents)
    print('Rendered pinned bootstrap; platform.yaml contains private runtime TLS material and must never be published.')


if __name__ == '__main__':
    main()

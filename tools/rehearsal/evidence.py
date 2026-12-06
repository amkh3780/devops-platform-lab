"""Closed-schema publication boundary. Runtime logs/configuration never enter reports."""
import hashlib
import json
import re
import struct
from pathlib import Path

SHA = re.compile(r'^[0-9a-f]{40}$')
PHASES = {'v1', 'self-healed', 'v2', 'reverted'}


def require(value, message):
    if not value:
        raise ValueError(message)


def public_stage(stage):
    keys = {'phase', 'capturedAt', 'expectedRevision', 'observedRevision', 'version',
            'replicas', 'sync', 'health', 'operation', 'elapsedSeconds', 'imageIDs'}
    require(set(stage) == keys, 'Unexpected stage fields')
    require(stage['phase'] in PHASES, 'Invalid phase')
    require(SHA.fullmatch(stage['expectedRevision']) and SHA.fullmatch(stage['observedRevision']), 'Invalid Git SHA')
    require(stage['expectedRevision'] == stage['observedRevision'], 'Revision mismatch')
    require(stage['version'] in {'v1', 'v2'}, 'Invalid version')
    require(stage['replicas'] == 1 and stage['sync'] == 'Synced' and stage['health'] == 'Healthy' and stage['operation'] == 'Succeeded', 'Unsuccessful stage')
    require(re.fullmatch(r'\d{4}-\d\d-\d\dT[0-9:.]+\+00:00', stage['capturedAt']), 'Invalid timestamp')
    require(isinstance(stage['elapsedSeconds'], (float, int)) and 0 <= stage['elapsedSeconds'] < 1200, 'Invalid duration')
    require(isinstance(stage['imageIDs'], list) and 1 <= len(stage['imageIDs']) <= 5, 'Invalid image count')
    require(all(re.fullmatch(r'(?:docker-pullable://)?[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}', s) for s in stage['imageIDs']), 'Invalid image IDs')
    return dict(stage)


def screenshot(path):
    path = Path(path)
    require(re.fullmatch(r'(v1|self-healed|v2|reverted)-(argo|workload)\.png', path.name), 'Invalid screenshot path')
    data = path.read_bytes()
    require(data[:8] == b'\x89PNG\r\n\x1a\n', 'Expected original PNG')
    width, height = struct.unpack('>II', data[16:24])
    require(600 <= width <= 2400 and 400 <= height <= 2400 and len(data) < 3_000_000, 'Invalid image bounds')
    return {'file': path.name, 'sha256': hashlib.sha256(data).hexdigest(), 'width': width, 'height': height}


def phase_contract(stages, revisions):
    contract = [('v1','a','v1'),('self-healed','a','v1'),('v2','b','v2'),('reverted','c','v1')]
    require(len(stages) == len(contract), 'Incomplete experiment')
    for stage, (phase, revision, version) in zip(stages, contract):
        require(stage['phase'] == phase and stage['expectedRevision'] == revisions[revision]
                and stage['observedRevision'] == revisions[revision] and stage['version'] == version,
                'Phase does not match public Git revision/version contract')


def publish(destination, *, mode, source_sha, revisions, stages, drift, checks, cleanup):
    require(mode in {'immutable-replay', 'live-branch'}, 'Invalid mode')
    require(SHA.fullmatch(source_sha), 'Invalid harness SHA')
    require(set(revisions) == {'a', 'b', 'c'} and all(SHA.fullmatch(x) for x in revisions.values()), 'Invalid revisions')
    phase_contract(stages, revisions)
    require(set(drift) == {'injectedReplicas', 'restoredReplicas', 'revisionUnchanged', 'elapsedSeconds'}, 'Invalid drift fields')
    require(drift['injectedReplicas'] == 2 and drift['restoredReplicas'] == 1 and drift['revisionUnchanged'] is True, 'Drift was not repaired')
    require(isinstance(drift['elapsedSeconds'], (int, float)) and 0 <= drift['elapsedSeconds'] <= 180, 'Invalid self-heal duration')
    allowed_checks = {'controllerNamespaceRBAC', 'podSecurityAdmission', 'projectRepositoryDenied', 'projectNamespaceDenied', 'projectPodDenied', 'viewerMutationDenied', 'adminDisabled', 'tlsVerified', 'publicGitHistoryVerified'}
    require(set(checks) == allowed_checks and all(x is True for x in checks.values()), 'Missing security checks')
    require(cleanup == {'ownedClusterAbsent': True, 'ownedBrowsersAbsent': True, 'privateRuntimeRemoved': True, 'globalKubeconfigUnchanged': True}, 'Cleanup not verified')
    folder = Path(destination)
    report = {'schemaVersion': 1, 'scope': 'disposable single-node Kind lab; no production availability claim',
              'mode': mode, 'harnessRevision': source_sha, 'revisions': revisions,
              'stages': [public_stage(s) for s in stages], 'drift': drift, 'checks': checks,
              'cleanup': cleanup, 'screenshots': [screenshot(p) for p in sorted(folder.glob('*.png'))]}
    require(len(report['screenshots']) == 8, 'Missing screenshot pairs')
    (folder / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')

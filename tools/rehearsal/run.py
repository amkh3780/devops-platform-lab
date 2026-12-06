#!/usr/bin/env python3
"""Disposable real Git-backed Argo CD acceptance. No workload kubectl apply."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

import yaml
from evidence import publish

ROOT = Path(__file__).resolve().parents[2]
REPO = 'https://github.com/amkh3780/devops-platform-lab.git'
APP = 'version-demo'
ARGO = 'argocd'
PROJECT = 'portfolio'


def require(value, message):
    if not value:
        raise RuntimeError(message)


def condition_true(resource, name):
    conditions = resource.get('status', {}).get('conditions') or []
    return any(x.get('type') == name and x.get('status') == 'True' for x in conditions)


def namespace_matches(documents, namespace):
    return all(item['kind'] in {'Namespace','CustomResourceDefinition'}
               or item.get('metadata',{}).get('namespace') == namespace for item in documents)


def forward_ready(output, port):
    # A Service port (443) may map to a different container port (8080).
    return re.search(r'^Forwarding from 127\.0\.0\.1:' + str(port) + r' -> [0-9]+$', output, re.M) is not None


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


class Lab:
    def __init__(self, mode, destination, revisions, branch):
        require(not subprocess.check_output(['git','status','--porcelain','--untracked-files=normal'], cwd=ROOT), 'Rehearsal requires a clean committed source tree')
        self.mode, self.destination, self.revisions, self.branch = mode, destination, revisions, branch
        self.name = 'portfolio-' + uuid.uuid4().hex[:12]
        (ROOT / 'build').mkdir(exist_ok=True)
        self.private = Path(tempfile.mkdtemp(prefix='private-', dir=ROOT / 'build'))
        self.private.chmod(0o700)
        self.config = self.private / 'kubeconfig'
        self.processes = []
        self.browser_identities = []
        self.browser_groups = set()
        self.log = (self.private / 'runtime.log').open('wb')
        self.stage = 'preflight'
        self.created = False
        self.global_kube = Path.home() / '.kube/config'
        self.global_before = fingerprint(self.global_kube)
        self.env = {**os.environ, 'KUBECONFIG': str(self.config), 'KIND_EXPERIMENTAL_PROVIDER': 'docker',
                    'PATH': str(ROOT / 'build/bin') + os.pathsep + os.environ['PATH']}
        # Never pass cloud or unrelated application credentials into spawned tools.
        for key in list(self.env):
            if key.startswith(('AWS_', 'AZURE_', 'GOOGLE_', 'JWT_', 'DATABASE_', 'DOCKER_HOST', 'KUBECONFIG_')) or any(x in key.upper() for x in ('TOKEN', 'SECRET', 'PASSWORD', 'CREDENTIAL')):
                self.env.pop(key, None)
        self.env['HOME'] = str(self.private / 'home')
        Path(self.env['HOME']).mkdir(mode=0o700)
        self.env['TMPDIR'] = str(self.private/'tmp')
        Path(self.env['TMPDIR']).mkdir(mode=0o700)
        self.stages, self.checks = [], {}
        self.drift = {}
        self.source_sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()

    def run(self, args, data=None, timeout=180, check=True):
        command = [str(x) for x in args]
        process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, env=self.env, start_new_session=True)
        try:
            stdout, stderr = process.communicate(input=data, timeout=timeout)
        except BaseException:
            # Playwright's browser can be detached in its own group. Resolve
            # that separately before stopping the unreaped tool process group.
            if hasattr(self,'browser_identities'):
                try: self.cleanup_browsers()
                except Exception: pass  # Final cleanup reports this independently; still stop the owned tool.
            try: os.killpg(process.pid,signal.SIGTERM)
            except ProcessLookupError: pass
            try: process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                try: os.killpg(process.pid,signal.SIGKILL)
                except ProcessLookupError: pass
                process.communicate(timeout=5)
            raise
        result = subprocess.CompletedProcess(command,process.returncode,stdout,stderr)
        self.log.write(result.stdout + result.stderr)
        self.log.flush()
        if result.returncode and 'wait' in [str(x) for x in args]:
            print('WAIT_DIAGNOSTIC '+result.stderr.decode(errors='replace')[:1200], flush=True)
        require(not check or result.returncode == 0, 'Command failed in ' + self.stage + ': ' + str(args[0]).split('/')[-1])
        return result

    def k(self, *args, namespace=ARGO, **kw):
        return self.run(['kubectl', '--kubeconfig', self.config, '--context', 'kind-'+self.name,
                         '--namespace', namespace, '--request-timeout=30s', *args], **kw)

    def resource(self, kind, name, namespace=ARGO):
        return json.loads(self.k('get', kind, name, '-o', 'json', namespace=namespace).stdout)

    def apply(self, obj, namespace=ARGO):
        # Only platform CRs/configuration are submitted here, never managed workload resources.
        require(obj.get('kind') in {'Application', 'AppProject'}, 'Harness apply boundary')
        return self.k('apply', '-f', '-', namespace=namespace, data=json.dumps(obj).encode())

    def wait(self, condition, timeout=300, interval=2):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if condition():
                return
            time.sleep(interval)
        raise RuntimeError('Bounded wait expired in ' + self.stage)

    def download(self, source, destination):
        with urllib.request.urlopen(source['url'], timeout=90) as response:
            body = response.read(10_000_001)
        require(len(body) <= 10_000_000 and hashlib.sha256(body).hexdigest() == source['sha256'], 'Upstream checksum mismatch')
        destination.write_bytes(body)

    def preflight(self):
        require(sys.platform == 'linux' and os.uname().machine == 'x86_64', 'Only Linux x86_64 is verified')
        require(os.cpu_count() >= 2, 'At least two CPUs required')
        memory = int(re.search(r'MemAvailable:\s+(\d+)', Path('/proc/meminfo').read_text()).group(1))
        require(memory >= 4_500_000, 'At least 4.5 GB available RAM required; run on disposable hosted runner')
        require(shutil.disk_usage(ROOT).free >= 12*1024**3, 'At least 12 GiB free disk required')
        # Require a local Unix Docker context, not a remote operator cluster/daemon.
        context = json.loads(self.run(['docker', 'context', 'inspect']).stdout)[0]
        require(context['Endpoints']['docker']['Host'].startswith('unix://'), 'Remote Docker context is forbidden')
        clusters = self.run(['kind', 'get', 'clusters']).stdout.decode().splitlines()
        require(self.name not in clusters, 'Cluster ownership collision')
        for name in ('kind', 'kubectl', 'openssl', 'certutil', 'node'):
            require(shutil.which(name, path=self.env['PATH']), 'Missing required executable: '+name)
        require(not self.destination.exists() or not any(self.destination.iterdir()), 'Use an empty evidence directory')
        self.destination.mkdir(parents=True, exist_ok=True)
        require(self.mode != 'live-branch' or self.branch == 'demo/live-gitops', 'Only the owned demonstration branch is supported')

    def verify_history(self):
        self.stage = 'verify-public-Git-history'
        public = self.private / 'public-git'
        self.run(['git', 'clone', '--no-checkout', REPO, public], timeout=120)
        a, b, c = [self.revisions[x] for x in ('a', 'b', 'c')]
        for sha in (a, b, c):
            require(re.fullmatch(r'[0-9a-f]{40}', sha), 'Expected immutable Git revision')
            self.run(['git', '-C', public, 'cat-file', '-e', sha+'^{commit}'])
        self.run(['git', '-C', public, 'merge-base', '--is-ancestor', a, b])
        self.run(['git', '-C', public, 'merge-base', '--is-ancestor', b, c])
        self.run(['git', '-C', public, 'diff', '--exit-code', a, c, '--', 'apps/version-demo'])
        message = self.run(['git', '-C', public, 'show', '-s', '--format=%B', c]).stdout.decode()
        require('This reverts commit '+b in message, 'C must be an actual Git revert of B')
        for sha, version in ((a, 'v1'), (b, 'v2'), (c, 'v1')):
            # Render through pinned kubectl Kustomize from each public immutable commit.
            tree = self.private / sha
            self.run(['git', '-C', public, 'worktree', 'add', '--detach', tree, sha])
            docs = list(yaml.safe_load_all(self.run(['kubectl', 'kustomize', tree / 'apps/version-demo']).stdout))
            cm = next(x for x in docs if x['kind'] == 'ConfigMap')
            require(cm['data']['version'] == version, 'Public revision version mismatch')
        self.checks['publicGitHistoryVerified'] = True

    def bootstrap(self):
        self.stage = 'create-owned-cluster'
        config = {'kind':'Cluster', 'apiVersion':'kind.x-k8s.io/v1alpha4',
                  'networking':{'apiServerAddress':'127.0.0.1'},
                  'nodes':[{'role':'control-plane'}]}
        path = self.private / 'kind.yaml'
        path.write_text(yaml.safe_dump(config))
        versions = json.loads((ROOT / 'versions.lock.json').read_text())
        self.created = True  # Cleanup also runs after partial creation.
        self.run(['kind','create','cluster','--name',self.name,'--kubeconfig',self.config,
                  '--config',path,'--image',versions['images']['kindNode'],'--wait','180s'], timeout=300)
        self.config.chmod(0o600)
        self.k('wait','--for=condition=Ready','nodes','--all','--timeout=90s')
        self.stage = 'verified-namespaced-Argo-bootstrap'
        sources = json.loads((ROOT / 'bootstrap/sources.lock.json').read_text())
        manifest, crds = self.private/'namespace-install.yaml', self.private/'crds.yaml'
        self.download(sources['namespaceInstall'], manifest)
        self.download(sources['crds'], crds)
        cert, key = self.private/'server.pem', self.private/'server.key'
        self.run(['openssl','req','-x509','-newkey','rsa:2048','-sha256','-nodes','-days','1',
                  '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1',
                  '-keyout',key,'-out',cert])
        key.chmod(0o600)
        self.tls = ssl.create_default_context(cafile=str(cert))
        nss = Path(self.env['HOME']) / '.pki/nssdb'
        nss.mkdir(parents=True, mode=0o700)
        self.run(['certutil','-N','-d','sql:'+str(nss),'--empty-password'])
        self.run(['certutil','-A','-d','sql:'+str(nss),'-n','owned-ephemeral-Argo','-t','C,,','-i',cert])
        rendered = self.private/'bootstrap'
        self.run(['python3','bootstrap/render.py','--manifest',manifest,'--crds',crds,
                  '--tls-cert',cert,'--tls-key',key,'--output-dir',rendered])
        for file in ('namespaces.yaml','crds.yaml'):
            self.k('apply','--server-side','-f',rendered/file, timeout=120)
        # kubectl wait1.34 errors on a just-created CRD with conditions:null.
        # Poll the actual API condition instead; absence/null never counts as ready.
        self.wait(lambda: all(condition_true(self.resource('customresourcedefinition', name), 'Established')
                              for name in ('applications.argoproj.io','appprojects.argoproj.io')), timeout=90, interval=1)
        for file, namespace in (('platform.yaml',ARGO),('workload-access.yaml',APP)):
            self.stage = 'apply-'+file.split('.')[0]
            require(namespace_matches(list(yaml.safe_load_all((rendered/file).read_text())),namespace), 'Bootstrap namespace mismatch')
            self.k('apply','-f',rendered/file, namespace=namespace, timeout=120)
        self.stage = 'wait-Argo-workloads'
        for kind,name in (('deployment','argocd-redis'),('deployment','argocd-repo-server'),('deployment','argocd-server'),('statefulset','argocd-application-controller')):
            self.k('rollout','status',kind+'/'+name,'--timeout=240s',timeout=260)
        self.k('delete','secret','argocd-initial-admin-secret','--ignore-not-found')
        cm = self.resource('configmap','argocd-cm')
        require(cm['data']['admin.enabled'] == 'false', 'Admin must be disabled')
        absent = self.k('get','secret','argocd-initial-admin-secret','--ignore-not-found','-o','name')
        require(not absent.stdout.strip(), 'Bootstrap admin secret remains')
        self.checks['adminDisabled'] = True
        self.argo_forward, self.argo_port = self.forward('service/argocd-server', 443, ARGO)
        self.argo_url = 'https://127.0.0.1:'+str(self.argo_port)
        self.wait(lambda: self.http('/healthz')[0] == 200, timeout=90)
        self.checks['tlsVerified'] = True
        self.project = yaml.safe_load((ROOT/'gitops/projects/portfolio.yaml').read_text())
        self.apply(self.project)
        self.application = yaml.safe_load((ROOT/'gitops/apps/version-demo.yaml').read_text())
        self.application['spec']['source']['targetRevision'] = self.branch if self.mode == 'live-branch' else self.revisions['a']
        self.apply(self.application)

    def forward(self, resource, target, namespace):
        with socket.socket() as reservation:
            reservation.bind(('127.0.0.1', 0))
            port = reservation.getsockname()[1]
        output = self.private / ('forward-'+uuid.uuid4().hex+'.log')
        with output.open('wb') as stream:
            process = subprocess.Popen(['kubectl','--kubeconfig',str(self.config),'--context','kind-'+self.name,
                                        '--namespace',namespace,'port-forward','--address','127.0.0.1',
                                        '--pod-running-timeout=60s',resource,f'{port}:{target}'],
                                       cwd=ROOT, env=self.env, stdout=stream, stderr=stream)
        self.processes.append(process)
        def owned_ready():
            require(process.poll() is None, 'Owned port-forward exited; refusing another listener')
            return forward_ready(output.read_text(),port)
        self.wait(owned_ready, timeout=70, interval=0.25)
        return process, port

    def http(self, path, method='GET', body=None):
        require(self.argo_forward.poll() is None, 'Owned UI forward is not running')
        request = urllib.request.Request(self.argo_url+path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                         headers={'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(request, context=self.tls, timeout=10) as response:
                return response.status, response.read(1_000_000)
        except urllib.error.HTTPError as error:
            return error.code, b''
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            return 0, b''

    def wait_revision(self, sha):
        def ready():
            app = self.resource('application',APP)
            status = app.get('status',{})
            self.latest_status = status
            return (status.get('sync',{}).get('revision') == sha and status.get('sync',{}).get('status') == 'Synced'
                    and status.get('health',{}).get('status') == 'Healthy'
                    and status.get('operationState',{}).get('phase') == 'Succeeded')
        self.wait(ready, timeout=360)
        self.k('rollout','status','deployment/'+APP,'--timeout=90s',namespace=APP,timeout=110)

    def capture(self, phase, sha, version, started):
        self.stage = 'capture-'+phase
        self.wait_revision(sha)
        deploy = self.resource('deployment',APP,APP)
        require(deploy['spec']['replicas'] == 1, 'Expected one desired replica')
        forward, app_port = self.forward('service/'+APP, 8080, APP)
        app_url = 'http://127.0.0.1:'+str(app_port)
        def response():
            try:
                require(forward.poll() is None, 'Owned workload forward is not running')
                with urllib.request.urlopen(app_url+'/version',timeout=5) as r:
                    return json.loads(r.read(4096)).get('version') == version
            except (OSError,ValueError):
                return False
        self.wait(response, timeout=60)
        pods = json.loads(self.k('get','pods','-l','app='+APP,'-o','json',namespace=APP).stdout)
        ids = sorted({s['imageID'] for p in pods['items'] for s in p.get('status',{}).get('containerStatuses',[]) if s.get('ready')})
        require(ids and all('@sha256:' in x for x in ids), 'Missing actual runtime image digest')
        identity = self.private/('browser-'+phase+'.json')
        self.browser_identities.append(identity)
        self.run(['node','tools/rehearsal/capture.cjs',phase,self.destination,self.argo_url,app_url,identity,self.name], timeout=120)
        require(self.cleanup_browsers(), 'Owned browser cleanup failed')
        forward.terminate()
        forward.wait(timeout=10)
        state = self.resource('application',APP)['status']
        require(state['sync']['revision'] == sha and state['sync']['status'] == 'Synced', 'Source moved during capture')
        self.stages.append({'phase':phase,'capturedAt':dt.datetime.now(dt.timezone.utc).isoformat(),
                            'expectedRevision':sha,'observedRevision':state['sync']['revision'],'version':version,
                            'replicas':1,'sync':state['sync']['status'],'health':state['health']['status'],
                            'operation':state['operationState']['phase'],'elapsedSeconds':round(time.monotonic()-started,3),'imageIDs':ids})
        print('VERIFIED_PHASE '+phase+' '+sha, flush=True)
        (self.destination/(phase+'.ready')).write_text(sha)

    def security_tests(self):
        self.stage = 'negative-runtime-security-tests'
        identity = 'system:serviceaccount:argocd:argocd-application-controller'
        for verb,resource,namespace,allowed in [('create','deployments.apps',APP,True),('get','pods',APP,True),
                                              ('create','secrets',APP,False),('get','secrets',APP,False),
                                              ('create','roles.rbac.authorization.k8s.io',APP,False),
                                              ('create','deployments.apps','default',False),('create','clusterroles','',False)]:
            result = self.k('auth','can-i',verb,resource,'--as='+identity,namespace=namespace or ARGO,check=False)
            require((result.returncode, result.stdout.strip()) == ((0,b'yes') if allowed else (1,b'no')), 'Controller RBAC mismatch or API failure')
        self.checks['controllerNamespaceRBAC'] = True
        pod = {'apiVersion':'v1','kind':'Pod','metadata':{'name':'denied-privileged','namespace':APP},
               'spec':{'containers':[{'name':'denied','image':'example.invalid/never-pulled:denial','securityContext':{'privileged':True}}]}}
        result = self.k('create','--dry-run=server','-f','-',data=json.dumps(pod).encode(),namespace=APP,check=False)
        require(result.returncode != 0 and b'violates PodSecurity' in result.stderr, 'PodSecurity admission did not reject privileged pod')
        self.checks['podSecurityAdmission'] = True
        for label, change in [('Repository',{'repoURL':'https://github.com/example/not-allowed.git'}),
                              ('Namespace',{}),('Pod',{'path':'scenarios/denied/pod','targetRevision':self.source_sha})]:
            self.stage = 'negative-project-'+label.lower()
            obj = json.loads(json.dumps(self.application))
            name = 'denied-'+label.lower()
            obj['metadata']['name'] = name
            obj['spec']['source'].update(change)
            if label == 'Namespace': obj['spec']['destination']['namespace'] = 'default'
            self.apply(obj)
            def rejected():
                s = self.resource('application',name).get('status',{})
                conditions = s.get('conditions',[])
                op = s.get('operationState',{})
                messages = [x.get('message','') for x in conditions] + [op.get('message','')]
                messages += [x.get('message','') for x in op.get('syncResult',{}).get('resources',[])]
                text = ' '.join(messages)
                if label == 'Repository':
                    return 'https://github.com/example/not-allowed.git' in text and 'not permitted' in text and 'portfolio' in text
                if label == 'Namespace':
                    return 'default' in text and 'allowed destinations' in text and 'portfolio' in text
                return 'Pod' in text and 'not permitted' in text and 'portfolio' in text
            self.wait(rejected, timeout=120)
            if label == 'Pod':
                absent = self.k('get','pod','forbidden-gitops-pod','--ignore-not-found','-o','name',namespace=APP)
                require(not absent.stdout.strip(), 'Forbidden Pod exists')
            self.k('delete','application',name)
            self.checks['project'+label+'Denied'] = True
        code, body = self.http('/api/v1/applications/'+APP)
        require(code == 200 and json.loads(body)['metadata']['name'] == APP, 'Read-only UI cannot read its application')
        for path,method,data in [('/api/v1/applications/'+APP+'/sync','POST',{}),('/api/v1/applications/'+APP,'DELETE',None),
                                 ('/api/v1/applications/'+APP+'/logs','GET',None)]:
            require(self.http(path,method,data)[0] == 403, 'Viewer received unexpected mutation/log access')
        self.checks['viewerMutationDenied'] = True

    def self_heal(self):
        self.stage = 'inject-real-replica-drift'
        sha = self.revisions['a']
        start = time.monotonic()
        result = json.loads(self.k('patch','deployment',APP,'--type=merge','-p','{"spec":{"replicas":2}}','-o','json',namespace=APP).stdout)
        require(result['spec']['replicas'] == 2, 'Drift was not initially observable')
        def repaired():
            app = self.resource('application',APP)['status']
            return self.resource('deployment',APP,APP)['spec']['replicas'] == 1 and app['sync']['revision'] == sha and app['sync']['status'] == 'Synced'
        self.wait(repaired,timeout=180,interval=0.5)
        self.drift = {'injectedReplicas':2,'restoredReplicas':1,'revisionUnchanged':True,'elapsedSeconds':round(time.monotonic()-start,3)}
        self.capture('self-healed',sha,'v1',start)

    def scenario(self):
        start = time.monotonic()
        self.capture('v1',self.revisions['a'],'v1',start)
        self.security_tests()
        self.self_heal()
        for key,phase,version in [('b','v2','v2'),('c','reverted','v1')]:
            self.stage = 'wait-'+phase
            start = time.monotonic()
            if self.mode == 'immutable-replay':
                self.k('patch','application',APP,'--type=merge','-p',json.dumps({'spec':{'source':{'targetRevision':self.revisions[key]}}}))
            # Live mode never changes the Application targetRevision; author advances real Git separately.
            self.capture(phase,self.revisions[key],version,start)

    def cleanup_browsers(self):
        """Resolve only the recorded/unique-marked Chromium groups, never pkill."""
        if not hasattr(self,'browser_identities'):
            return True
        marker = ('--class=portfolio-'+self.name).encode()
        def state(pid):
            try:
                fields = Path(f'/proc/{pid}/stat').read_text().rpartition(')')[2].split()
                return fields[0], int(fields[2]), fields[19]
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                return None
        def owned(pid):
            try:
                directory = Path(f'/proc/{pid}')
                return directory.stat().st_uid == os.getuid() and marker in (directory/'cmdline').read_bytes().split(b'\0')
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                return False
        # The private identity records the browser's actual detached PID, not Node.
        for path in self.browser_identities:
            if path.exists():
                identity = json.loads(path.read_text())
                require(set(identity) == {'pid','starttime','owner'} and identity['owner'] == self.name, 'Invalid private browser identity')
                pid = identity['pid']
                require(isinstance(pid,int) and pid>1, 'Invalid browser PID')
                current = state(pid)
                if current is not None and current[0] != 'Z':
                    require(current[2] == identity['starttime'] and owned(pid) and current[1] == pid, 'Browser process identity changed')
                self.browser_groups.add(pid)
        # Covers interruption during launch, before launchServer returns its PID.
        for path in Path('/proc').iterdir():
            if path.name.isdigit():
                pid = int(path.name)
                current = state(pid)
                if current and current[0] != 'Z' and current[1] == pid and owned(pid):
                    self.browser_groups.add(pid)
        def owned_profile(pid):
            try:
                args = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
                prefix = ('--user-data-dir='+str(self.private/'tmp')+'/').encode()
                return any(arg.startswith(prefix) for arg in args)
            except (FileNotFoundError,ProcessLookupError,PermissionError):
                return False
        def members(group):
            return [int(p.name) for p in Path('/proc').iterdir() if p.name.isdigit()
                    and (item:=state(int(p.name))) and item[0] != 'Z' and item[1] == group]
        for group in self.browser_groups:
            present = members(group)
            if not present: continue
            require(any(owned(pid) or owned_profile(pid) for pid in present), 'Unverified browser process group')
            try: os.killpg(group,signal.SIGTERM)
            except ProcessLookupError: pass
            end = time.monotonic()+10
            while members(group) and time.monotonic()<end: time.sleep(0.1)
            if members(group):
                require(any(owned(pid) or owned_profile(pid) for pid in members(group)), 'Unverified browser process group')
                try: os.killpg(group,signal.SIGKILL)
                except ProcessLookupError: pass
                end = time.monotonic()+5
                while members(group) and time.monotonic()<end: time.sleep(0.1)
            if members(group): return False
        return True

    def cleanup(self):
        self.stage = 'scoped-cleanup'
        errors = []
        browsers_absent = False
        try: browsers_absent = self.cleanup_browsers()
        except Exception: errors.append('owned-browser')
        for process in self.processes:
            try:
                if process.poll() is None:
                    process.terminate()
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
            except Exception:
                errors.append('owned-process')
        absent = not self.created
        try:
            if self.created:
                # Unique name chosen before creation; never global prune or arbitrary caller names.
                try:
                    self.run(['kind','delete','cluster','--name',self.name,'--kubeconfig',self.config],check=False,timeout=90)
                except Exception:
                    errors.append('cluster-delete')
                try:
                    absent = self.name not in self.run(['kind','get','clusters']).stdout.decode().splitlines()
                    result = self.run(['docker','ps','-aq','--filter','label=io.x-k8s.kind.cluster='+self.name])
                    absent = absent and not result.stdout.strip()
                except Exception:
                    absent = False
        finally:
            # Runtime credentials are removed even if cluster deletion/probing fails.
            self.log.close()
            shutil.rmtree(self.private)
        return {'ownedClusterAbsent':absent and not errors,'ownedBrowsersAbsent':browsers_absent,'privateRuntimeRemoved':not self.private.exists(),
                'globalKubeconfigUnchanged':self.global_before == fingerprint(self.global_kube)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',choices=['immutable-replay','live-branch'],default='immutable-replay')
    parser.add_argument('--output',type=Path,default=ROOT/'build/evidence')
    parser.add_argument('--revisions',type=Path,default=ROOT/'scenarios/revisions.json')
    parser.add_argument('--branch',default='demo/live-gitops')
    args = parser.parse_args()
    revisions = json.loads(args.revisions.read_text())
    require(set(revisions) == {'a','b','c'}, 'Invalid revision lock')
    lab = Lab(args.mode,args.output.resolve(),revisions,args.branch)
    def interrupt(signum,frame):
        raise RuntimeError('Run interrupted')
    signal.signal(signal.SIGTERM,interrupt)
    signal.signal(signal.SIGINT,interrupt)
    success = False
    try:
        lab.preflight()
        lab.verify_history()
        lab.bootstrap()
        lab.scenario()
        success = True
    except Exception as error:
        print('FAILED_STAGE '+lab.stage+' '+type(error).__name__,flush=True)
        # Only a bounded safe resource summary is printed, never logs or raw resource data.
        if lab.created:
            for kind in ['pods','applications']:
                result = lab.k('get',kind,'--no-headers',check=False)
                print(result.stdout.decode()[:4000],flush=True)
        raise
    finally:
        cleanup = lab.cleanup()
        print('CLEANUP '+json.dumps(cleanup),flush=True)
    if success:
        publish(lab.destination,mode=lab.mode,source_sha=lab.source_sha,revisions=revisions,
                stages=lab.stages,drift=lab.drift,checks=lab.checks,cleanup=cleanup)
        for marker in lab.destination.glob('*.ready'): marker.unlink()
        print('VERIFIED_REPORT summary.json',flush=True)


if __name__ == '__main__':
    main()

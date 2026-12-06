import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).parents[1]
sys.path.insert(0,str(root/'tools/rehearsal'))
spec = importlib.util.spec_from_file_location('runner',root/'tools/rehearsal/run.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunnerBoundary(unittest.TestCase):
    def bare(self, directory):
        lab = object.__new__(runner.Lab)
        lab.name = 'portfolio-ownedtest'
        lab.private = Path(directory)/'private'
        lab.private.mkdir(mode=0o700)
        (lab.private/'signing.key').write_text('PRIVATE_CANARY_DO_NOT_PUBLISH')
        lab.config = lab.private/'kubeconfig'
        lab.log = io.BytesIO()
        lab.processes = []
        lab.created = True
        lab.global_kube = Path(directory)/'untouched-global'
        lab.global_kube.write_text('operator-owned')
        lab.global_before = runner.fingerprint(lab.global_kube)
        return lab

    def test_cleanup_deletion_exception_still_removes_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            lab = self.bare(folder)
            calls = []
            def fail_delete(args, **kw):
                calls.append(args)
                if args[:2] == ['kind','delete']:
                    raise subprocess.TimeoutExpired('kind',90)
                return subprocess.CompletedProcess(args,0,b'',b'')
            lab.run = fail_delete
            result = lab.cleanup()
            self.assertFalse(result['ownedClusterAbsent'])
            self.assertTrue(result['privateRuntimeRemoved'])
            self.assertTrue(result['globalKubeconfigUnchanged'])
            self.assertEqual(calls[0],['kind','delete','cluster','--name','portfolio-ownedtest','--kubeconfig',lab.config])
            self.assertEqual(lab.global_kube.read_text(),'operator-owned')

    def test_kubectl_always_scopes_private_context_namespace(self):
        with tempfile.TemporaryDirectory() as folder:
            lab = self.bare(folder)
            lab.run = lambda args, **kw: args
            command = lab.k('get','pods',namespace='version-demo')
            self.assertIn('--kubeconfig',command)
            self.assertIn('kind-portfolio-ownedtest',command)
            self.assertIn('version-demo',command)
            self.assertNotIn('use-context',command)
            lab.log.close()

    def test_apply_cannot_submit_workload(self):
        lab = object.__new__(runner.Lab)
        with self.assertRaisesRegex(RuntimeError,'Harness apply boundary'):
            lab.apply({'kind':'Deployment'})

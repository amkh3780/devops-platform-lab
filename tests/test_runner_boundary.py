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


class LiveProcessOwnership(unittest.TestCase):
    def module(self):
        spec = importlib.util.spec_from_file_location('coordinator',root/'tools/rehearsal/wait_phase.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_stop_with_missing_identity_is_safe(self):
        module = self.module()
        with tempfile.TemporaryDirectory() as folder, patch.object(module, 'IDENTITY', Path(folder)/'absent'), patch.object(sys, 'argv',['wait_phase.py','stop']), patch.object(module.os,'kill') as kill:
            module.main()
            kill.assert_not_called()

    def test_reused_pid_does_not_receive_a_signal(self):
        import json
        module = self.module()
        with tempfile.TemporaryDirectory() as folder:
            identity = Path(folder)/'identity'
            identity.write_text(json.dumps({'pid':12345,'starttime':'100'}))
            with patch.object(module,'IDENTITY',identity), patch.object(sys,'argv',['wait_phase.py','stop']), patch.object(module,'process_identity',return_value={'pid':12345,'starttime':'200'}), patch.object(module.os,'kill') as kill:
                module.main()
                kill.assert_not_called()


class CRDColdStart(unittest.TestCase):
    def test_missing_null_false_conditions_are_not_established(self):
        for obj in [{}, {'status':{}}, {'status':{'conditions':None}}, {'status':{'conditions':[]}},
                    {'status':{'conditions':[{'type':'Established','status':'False'}]}},
                    {'status':{'conditions':[{'type':'NamesAccepted','status':'True'}]}}]:
            with self.subTest(obj=obj):
                self.assertFalse(runner.condition_true(obj,'Established'))
        self.assertTrue(runner.condition_true({'status':{'conditions':[{'type':'Established','status':'True'}]}},'Established'))


class BootstrapNamespaceBoundary(unittest.TestCase):
    def test_metadata_namespace_must_match_explicit_command_namespace(self):
        role = {'kind':'Role','metadata':{'namespace':'version-demo'}}
        self.assertFalse(runner.namespace_matches([role],'argocd'))
        self.assertTrue(runner.namespace_matches([role],'version-demo'))
        self.assertFalse(runner.namespace_matches([role,{'kind':'Secret','metadata':{'namespace':'argocd'}}],'version-demo'))
        self.assertTrue(runner.namespace_matches([{'kind':'CustomResourceDefinition'}],'argocd'))


class OwnedForwardReadiness(unittest.TestCase):
    def test_service_port_can_map_to_different_container_port(self):
        self.assertTrue(runner.forward_ready('Forwarding from 127.0.0.1:19443 -> 8080\n',19443))
        self.assertFalse(runner.forward_ready('Forwarding from 127.0.0.1:19999 -> 8080\n',19443))
        self.assertFalse(runner.forward_ready('error: unable to listen on any of the requested ports',19443))


class TimedOutOwnedSubprocess(unittest.TestCase):
    def test_timeout_terminates_exact_owned_process_group(self):
        from unittest.mock import Mock
        lab = object.__new__(runner.Lab)
        lab.env = {}
        lab.log = io.BytesIO()
        lab.stage = 'capture'
        process = Mock(pid=4112)
        process.communicate.side_effect = [subprocess.TimeoutExpired('node',120),(b'',b'')]
        with patch.object(runner.subprocess,'Popen',return_value=process) as popen, patch.object(runner.os,'killpg') as kill:
            with self.assertRaises(subprocess.TimeoutExpired):
                lab.run(['node','capture.cjs'],timeout=120)
            self.assertTrue(popen.call_args.kwargs['start_new_session'])
            kill.assert_called_once_with(4112,runner.signal.SIGTERM)
        lab.log.close()


class BrowserIdentityBoundary(unittest.TestCase):
    def test_private_identity_cannot_signal_an_unrelated_process(self):
        import json
        import os
        lab = object.__new__(runner.Lab)
        with tempfile.TemporaryDirectory() as folder:
            lab.private = Path(folder)
            lab.name = 'portfolio-private-test'
            identity = lab.private/'browser-v1.json'
            identity.write_text(json.dumps({'pid':os.getpid(),'starttime':'0','owner':lab.name}))
            lab.browser_identities = [identity]
            lab.browser_groups = set()
            with patch.object(runner.os,'killpg') as kill, self.assertRaisesRegex(RuntimeError,'identity changed'):
                lab.cleanup_browsers()
            kill.assert_not_called()


class IndependentTimeoutCleanup(unittest.TestCase):
    def test_browser_probe_failure_cannot_skip_owned_node_termination(self):
        from unittest.mock import Mock
        lab = object.__new__(runner.Lab)
        lab.env, lab.log, lab.stage, lab.browser_identities = {}, io.BytesIO(), 'capture', []
        lab.cleanup_browsers = Mock(side_effect=RuntimeError('Unverified browser identity'))
        process = Mock(pid=4113)
        process.communicate.side_effect = [subprocess.TimeoutExpired('node',120),(b'',b'')]
        with patch.object(runner.subprocess,'Popen',return_value=process), patch.object(runner.os,'killpg') as kill:
            with self.assertRaises(subprocess.TimeoutExpired): lab.run(['node','capture.cjs'])
            kill.assert_called_once_with(4113,runner.signal.SIGTERM)
        lab.log.close()

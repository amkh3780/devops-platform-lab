import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('evidence', Path(__file__).parents[1] / 'tools/rehearsal/evidence.py')
evidence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evidence)


class EvidenceBoundary(unittest.TestCase):
    def test_unknown_private_fields_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Unexpected stage fields'):
            evidence.public_stage({'token': 'PRIVATE_CANARY_DO_NOT_PUBLISH', 'kubeconfig': '/private/runtime/config'})

    def test_revision_and_unhealthy_claims_rejected(self):
        stage = dict(phase='v1', capturedAt='2026-12-06T09:00:00+00:00', expectedRevision='a'*40, observedRevision='a'*40,
                     version='v1', replicas=1, sync='Synced', health='Healthy', operation='Succeeded', elapsedSeconds=1,
                     imageIDs=['docker.io/library/python@sha256:'+'1'*64])
        self.assertEqual(evidence.public_stage(stage), stage)
        for field, value in [('observedRevision', 'b'*40), ('sync', 'OutOfSync'), ('imageIDs', ['PRIVATE_CANARY'])]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                evidence.public_stage({**stage, field: value})

    def test_raw_log_cannot_be_screenshot(self):
        with self.assertRaisesRegex(ValueError, 'Invalid screenshot path'):
            evidence.screenshot('runtime.log')

    def test_phase_cannot_claim_another_revision_or_version(self):
        revisions = {'a':'a'*40, 'b':'b'*40, 'c':'c'*40}
        stages = [dict(phase=p, expectedRevision=revisions[k], observedRevision=revisions[k], version=v)
                  for p,k,v in [('v1','a','v1'),('self-healed','a','v1'),('v2','b','v2'),('reverted','c','v1')]]
        evidence.phase_contract(stages, revisions)
        for field,value in [('expectedRevision','a'*40),('observedRevision','a'*40),('version','v1')]:
            mutated = [dict(x) for x in stages]
            mutated[2][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,'Phase does not match'):
                evidence.phase_contract(mutated, revisions)

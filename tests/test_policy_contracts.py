"""Exercise real Conftest and Kubeconform executables, not copies of the rules.

The fixture's fake immutable image is never pulled. tools/validate.py separately
checks the actual rendered application, so fixture success cannot hide drift.
"""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/policy"
spec = importlib.util.spec_from_file_location("lab_validate", ROOT / "tools/validate.py")
validate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate)


def load(name):
    return validate.parse_documents((FIXTURE / name).read_text(), name)


class WorkloadPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        validate.binary("conftest")
        cls.good = load("workload.yaml")

    def deny(self, docs, rule):
        with self.assertRaises(validate.ValidationError) as failure:
            validate.conftest(docs, "workload")
        self.assertIn(rule + ":", str(failure.exception))

    def test_allowed_complete_workload(self):
        self.assertIn("0 failures", validate.conftest(self.good, "workload"))

    def test_object_boundaries(self):
        cases = []
        missing = deepcopy(self.good[:2]); cases.append(("missing ConfigMap", missing, "W001"))
        duplicate = deepcopy(self.good + [self.good[0]]); cases.append(("duplicate Deployment", duplicate, "W001"))
        secret = deepcopy(self.good); secret.append({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "fixture", "namespace": "version-demo"}})
        cases.append(("injected Secret", secret, "W002"))
        foreign = deepcopy(self.good); foreign[1]["metadata"]["namespace"] = "default"; cases.append(("foreign namespace", foreign, "W003"))
        for name, docs, rule in cases:
            with self.subTest(name=name): self.deny(docs, rule)

    def test_pod_and_container_security_mutations(self):
        cases = [
            ("replicas", "W004", lambda d, p, c: d[0]["spec"].update(replicas=2)),
            ("sidecar", "W005", lambda d, p, c: p["containers"].append(deepcopy(c))),
            ("init container", "W005", lambda d, p, c: p.update(initContainers=[deepcopy(c)])),
            ("host network", "W005", lambda d, p, c: p.update(hostNetwork=True)),
            ("host PID", "W005", lambda d, p, c: p.update(hostPID=True)),
            ("host IPC", "W005", lambda d, p, c: p.update(hostIPC=True)),
            ("custom service account", "W005", lambda d, p, c: p.update(serviceAccountName="controller")),
            ("token automount", "W006", lambda d, p, c: p.update(automountServiceAccountToken=True)),
            ("missing token control", "W006", lambda d, p, c: p.pop("automountServiceAccountToken")),
            ("service env", "W006", lambda d, p, c: p.update(enableServiceLinks=True)),
            ("root UID", "W007", lambda d, p, c: p["securityContext"].update(runAsUser=0)),
            ("root GID", "W007", lambda d, p, c: p["securityContext"].update(runAsGroup=0)),
            ("nonroot disabled", "W007", lambda d, p, c: p["securityContext"].update(runAsNonRoot=False)),
            ("seccomp unconfined", "W007", lambda d, p, c: p["securityContext"].update(seccompProfile={"type": "Unconfined"})),
            ("privileged", "W008", lambda d, p, c: c["securityContext"].update(privileged=True)),
            ("escalation", "W008", lambda d, p, c: c["securityContext"].update(allowPrivilegeEscalation=True)),
            ("writable root", "W008", lambda d, p, c: c["securityContext"].update(readOnlyRootFilesystem=False)),
            ("capability added", "W008", lambda d, p, c: c["securityContext"]["capabilities"].update(add=["NET_ADMIN"])),
            ("capability not dropped", "W008", lambda d, p, c: c["securityContext"]["capabilities"].update(drop=[])),
            ("container root override", "W008", lambda d, p, c: c["securityContext"].update(runAsUser=0)),
            ("mutable image tag", "W009", lambda d, p, c: c.update(image="python:latest")),
            ("malformed digest", "W009", lambda d, p, c: c.update(image="python@sha256:aaaa")),
            ("secret env", "W010", lambda d, p, c: c.update(envFrom=[{"secretRef": {"name": "fixture"}}])),
            ("missing limits", "W011", lambda d, p, c: c["resources"].pop("limits")),
            ("overbudget cpu", "W011", lambda d, p, c: c["resources"]["limits"].update(cpu="999m")),
            ("overbudget memory", "W011", lambda d, p, c: c["resources"]["limits"].update(memory="999Mi")),
            ("request above limit", "W011", lambda d, p, c: c["resources"]["requests"].update(cpu="200m")),
            ("zero request", "W011", lambda d, p, c: c["resources"]["requests"].update(cpu="0m")),
            ("missing readiness", "W012", lambda d, p, c: c.pop("readinessProbe")),
            ("missing startup", "W012", lambda d, p, c: c.pop("startupProbe")),
            ("foreign probe host", "W012", lambda d, p, c: c["livenessProbe"]["httpGet"].update(host="other.example.invalid")),
            ("exec probe", "W012", lambda d, p, c: c.update(livenessProbe={"exec": {"command": ["true"]}})),
            ("host port", "W013", lambda d, p, c: c["ports"][0].update(hostPort=8080)),
            ("hostPath", "W014", lambda d, p, c: p["volumes"][0].update(hostPath={"path": "/"})),
            ("secret volume", "W014", lambda d, p, c: p["volumes"].append({"name": "secret", "secret": {"secretName": "fixture"}})),
            ("writable config", "W014", lambda d, p, c: c["volumeMounts"][0].update(readOnly=False)),
        ]
        for name, rule, mutate in cases:
            with self.subTest(name=name):
                docs = deepcopy(self.good)
                pod = docs[0]["spec"]["template"]["spec"]
                mutate(docs, pod, pod["containers"][0])
                self.deny(docs, rule)

    def test_service_and_configmap_mutations(self):
        cases = [
            ("NodePort", "W015", lambda d: d[1]["spec"].update(type="NodePort")),
            ("external IP", "W015", lambda d: d[1]["spec"].update(externalIPs=["192.0.2.1"])),
            ("wrong selector", "W015", lambda d: d[1]["spec"].update(selector={"app": "other"})),
            ("extra service port", "W015", lambda d: d[1]["spec"]["ports"].append({"port": 22, "targetPort": 22})),
            ("unhashed config", "W016", lambda d: d[2]["metadata"].update(name="version-demo")),
            ("unbounded config keys", "W016", lambda d: d[2]["data"].update(other="fixture")),
            ("binary config", "W016", lambda d: d[2].update(binaryData={"fixture": "dGVzdA=="})),
            ("unsupported version", "W016", lambda d: d[2]["data"].update(version="v999")),
        ]
        for name, rule, mutate in cases:
            with self.subTest(name=name):
                docs = deepcopy(self.good); mutate(docs); self.deny(docs, rule)


class GitOpsPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        validate.binary("conftest")
        cls.good = load("project.yaml") + load("application.yaml")

    def test_allowed_exact_boundaries_and_commit_replay(self):
        self.assertIn("0 failures", validate.conftest(self.good, "gitops"))
        docs = deepcopy(self.good)
        docs[1]["spec"]["source"]["targetRevision"] = "a" * 40
        self.assertIn("0 failures", validate.conftest(docs, "gitops"))

    def test_project_mutations(self):
        mutations = [
            ("wildcard repository", lambda s: s.update(sourceRepos=["*"])),
            ("second repository", lambda s: s["sourceRepos"].append("https://example.invalid/other.git")),
            ("wildcard namespace", lambda s: s["destinations"][0].update(namespace="*")),
            ("foreign cluster", lambda s: s["destinations"][0].update(server="https://example.invalid")),
            ("second namespace", lambda s: s["destinations"].append({"server": "https://kubernetes.default.svc", "namespace": "default"})),
            ("cluster role permission", lambda s: s.update(clusterResourceWhitelist=[{"group": "rbac.authorization.k8s.io", "kind": "ClusterRole"}])),
            ("Secret permission", lambda s: s["namespaceResourceWhitelist"].append({"group": "", "kind": "Secret"})),
            ("Pod create permission", lambda s: s["namespaceResourceWhitelist"].append({"group": "", "kind": "Pod"})),
            ("RBAC role permission", lambda s: s["namespaceResourceWhitelist"].append({"group": "rbac.authorization.k8s.io", "kind": "Role"})),
            ("wildcard kinds", lambda s: s.update(namespaceResourceWhitelist=[{"group": "*", "kind": "*"}])),
            ("embedded role", lambda s: s.update(roles=[{"name": "admin", "policies": ["p, proj:portfolio:admin, applications, *, portfolio/*, allow"]}])),
        ]
        for name, mutate in mutations:
            with self.subTest(name=name):
                docs = deepcopy(self.good); mutate(docs[0]["spec"])
                with self.assertRaisesRegex(validate.ValidationError, "G002:"):
                    validate.conftest(docs, "gitops")

    def test_application_mutations(self):
        mutations = [
            ("default project", lambda s: s.update(project="default")),
            ("foreign repo", lambda s: s["source"].update(repoURL="https://example.invalid/other.git")),
            ("foreign path", lambda s: s["source"].update(path="bootstrap")),
            ("foreign destination", lambda s: s["destination"].update(namespace="argocd")),
            ("plugin", lambda s: s["source"].update(plugin={"name": "arbitrary"})),
            ("helm override", lambda s: s["source"].update(helm={"valueFiles": ["../../private"]})),
            ("multiple source injection", lambda s: s.update(sources=[])),
            ("disabled heal", lambda s: s["syncPolicy"]["automated"].update(selfHeal=False)),
            ("disabled prune", lambda s: s["syncPolicy"]["automated"].update(prune=False)),
            ("empty app", lambda s: s["syncPolicy"]["automated"].update(allowEmpty=True)),
            ("namespace auto create", lambda s: s["syncPolicy"].update(syncOptions=["CreateNamespace=true"])),
        ]
        for name, mutate in mutations:
            with self.subTest(name=name):
                docs = deepcopy(self.good); mutate(docs[1]["spec"])
                with self.assertRaisesRegex(validate.ValidationError, "G003:"):
                    validate.conftest(docs, "gitops")

    def test_missing_and_foreign_control_objects(self):
        with self.assertRaisesRegex(validate.ValidationError, "G001:"):
            validate.conftest(self.good[:1], "gitops")
        docs = deepcopy(self.good); docs[0]["metadata"]["namespace"] = "default"
        with self.assertRaisesRegex(validate.ValidationError, "G002:"):
            validate.conftest(docs, "gitops")


class BootstrapPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        validate.binary("conftest")
        cls.good = validate.bootstrap_documents()

    def test_actual_public_bootstrap_subset(self):
        self.assertIn("0 failures", validate.conftest(self.good, "bootstrap"))
        self.assertFalse(any(o["kind"] == "Secret" for o in self.good))

    def test_boundary_mutations(self):
        cases = [
            ("cluster role", "B001", lambda d: d.append({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole", "metadata": {"name": "extra"}, "rules": []})),
            ("all resources", "B002", lambda d: d[2]["rules"][0].update(resources=["*"])),
            ("secret read", "B002", lambda d: d[2]["rules"][0]["resources"].append("secrets")),
            ("pod exec", "B002", lambda d: d[2]["rules"][0]["resources"].append("pods/exec")),
            ("pod create", "B002", lambda d: d[2]["rules"][0]["verbs"].append("create")),
            ("observer write", "B002", lambda d: d[4]["rules"][0]["verbs"].append("patch")),
            ("foreign Role namespace", "B002", lambda d: d[2]["metadata"].update(namespace="default")),
            ("cluster role binding", "B003", lambda d: d[3]["roleRef"].update(kind="ClusterRole")),
            ("foreign service account", "B003", lambda d: d[3]["subjects"][0].update(namespace="default")),
            ("extra subject", "B003", lambda d: d[3]["subjects"].append({"kind": "Group", "name": "system:authenticated"})),
            ("privileged PSA", "B004", lambda d: d[1]["metadata"]["labels"].update({"pod-security.kubernetes.io/enforce": "privileged"})),
            ("floating PSA version", "B004", lambda d: d[1]["metadata"]["labels"].update({"pod-security.kubernetes.io/enforce-version": "latest"})),
        ]
        for name, rule, mutate in cases:
            with self.subTest(name=name):
                docs = deepcopy(self.good)
                mutate(docs)
                with self.assertRaisesRegex(validate.ValidationError, rule + ":"):
                    validate.conftest(docs, "bootstrap")


class SchemaPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        validate.binary("kubeconform")
        cls.cache = ROOT / "build/policy-schemas"
        cls.lock = validate.schema_files(cls.cache, offline=True)
        cls.good = load("workload.yaml")

    def check_schema(self, docs):
        return validate.kubeconform(yaml.safe_dump_all(docs), self.cache, self.lock["kubernetes_version"])

    def test_known_workload_strict_schema(self):
        self.assertIn("Valid: 3", self.check_schema(self.good))

    def test_unknown_fields_wrong_types_and_unknown_kinds_fail(self):
        mutations = [
            ("unknown field", lambda d: d[0]["spec"].update(replicaz=1)),
            ("wrong type", lambda d: d[0]["spec"].update(replicas="one")),
            ("unknown GVK", lambda d: d[0].update(kind="MadeUpKind")),
        ]
        for name, mutate in mutations:
            with self.subTest(name=name):
                docs = deepcopy(self.good); mutate(docs)
                with self.assertRaises(validate.ValidationError): self.check_schema(docs)


class ValidatorIntegrityTests(unittest.TestCase):
    def test_duplicate_yaml_keys_rejected_before_policy(self):
        with self.assertRaisesRegex(validate.ValidationError, "duplicate YAML"):
            validate.parse_documents("kind: Service\nkind: Deployment\n", "fixture")

    def test_empty_non_mapping_and_non_json_yaml_rejected(self):
        for text in ["", "---\n", "- list", "date: 2026-01-01", "value: .nan"]:
            with self.subTest(text=text):
                with self.assertRaises(validate.ValidationError): validate.parse_documents(text, "fixture")

    def test_bound_rendered_input_size(self):
        with self.assertRaisesRegex(validate.ValidationError, "2 MiB"):
            validate.parse_documents("a: " + "x" * validate.MAX_DOCUMENT_BYTES, "fixture")

    def test_cached_schema_tampering_fails_without_network(self):
        lock = json.loads((ROOT / "policy/schemas.lock.json").read_text())
        with tempfile.TemporaryDirectory() as temporary, patch.object(validate.urllib.request, "urlopen") as network:
            (Path(temporary) / lock["files"][0]["name"]).write_text("{}")
            with self.assertRaisesRegex(validate.ValidationError, "checksum mismatch"):
                validate.schema_files(Path(temporary), offline=True)
            network.assert_not_called()

    def test_missing_offline_schema_fails_without_network(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(validate.urllib.request, "urlopen") as network:
            with self.assertRaisesRegex(validate.ValidationError, "offline mode"):
                validate.schema_files(Path(temporary), offline=True)
            network.assert_not_called()


if __name__ == "__main__":
    unittest.main()

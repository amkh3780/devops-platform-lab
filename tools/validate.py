#!/usr/bin/env python3
"""Fail-closed static gate for the owned, rendered GitOps lab workload.

Uses checksum-pinned local binaries installed by tools/install.py. This gate
checks desired configuration; runtime RBAC and reconciliation need rehearsal.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request

import yaml

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build/bin"
POLICY = ROOT / "policy"
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024


class ValidationError(RuntimeError):
    """A gate failed without exposing a Python stack trace to normal callers."""


class UniqueKeyLoader(yaml.SafeLoader):
    """Kubernetes YAML with duplicate keys must fail before policy conversion."""


def unique_mapping(loader, node, deep=False):
    loader.flatten_mapping(node)
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValidationError(f"duplicate YAML mapping key: {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping
)


def parse_documents(text: str, label: str) -> list[dict]:
    if len(text.encode()) > MAX_DOCUMENT_BYTES:
        raise ValidationError(f"{label}: rendered input exceeds 2 MiB bound")
    try:
        docs = [doc for doc in yaml.load_all(text, Loader=UniqueKeyLoader) if doc is not None]
    except (yaml.YAMLError, TypeError, ValueError) as error:
        raise ValidationError(f"{label}: invalid YAML ({type(error).__name__})") from error
    if not docs or any(not isinstance(doc, dict) for doc in docs):
        raise ValidationError(f"{label}: expected nonempty Kubernetes document mappings")
    try:
        json.dumps({"objects": docs}, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ValidationError(f"{label}: documents must contain JSON-compatible values") from error
    return docs


def run(command: list[str], *, timeout: int = 45) -> str:
    try:
        result = subprocess.run(
            command, cwd=ROOT, text=True, capture_output=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValidationError(f"{Path(command[0]).name}: execution failed ({type(error).__name__})") from error
    if result.returncode:
        # Configuration in this public synthetic lab is publishable. The runtime
        # harness independently sanitizes cluster evidence and never calls this
        # tool against real credentials or secret-bearing user manifests.
        detail = (result.stdout + result.stderr).strip()
        raise ValidationError(f"{Path(command[0]).name} failed ({result.returncode}):\n{detail}")
    return result.stdout.strip()


def binary(name: str) -> str:
    path = BIN / name
    if not path.is_file() or not shutil.which(str(path)):
        raise ValidationError(f"missing build/bin/{name}; run python3 tools/install.py")
    return str(path)


def schema_files(cache: Path, *, offline: bool = False) -> dict:
    lock = json.loads((POLICY / "schemas.lock.json").read_text())
    version, commit = lock["kubernetes_version"], lock["registry_commit"]
    cache.mkdir(parents=True, exist_ok=True)
    for entry in lock["files"]:
        name, digest = entry["name"], entry["sha256"]
        path = cache / name
        if path.is_file():
            if path.stat().st_size > MAX_DOCUMENT_BYTES or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValidationError(f"cached schema checksum mismatch: {name}")
            continue
        if offline:
            raise ValidationError(f"schema not cached in offline mode: {name}")
        url = (
            "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/"
            f"{commit}/v{version}-standalone-strict/{name}"
        )
        try:
            with urllib.request.urlopen(url, timeout=40) as response:
                content = response.read(MAX_DOCUMENT_BYTES + 1)
        except OSError as error:
            raise ValidationError(f"schema download failed: {name} ({type(error).__name__})") from error
        if len(content) > MAX_DOCUMENT_BYTES or hashlib.sha256(content).hexdigest() != digest:
            raise ValidationError(f"downloaded schema checksum mismatch: {name}")
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as temporary:
            temporary.write(content)
            temporary_path = Path(temporary.name)
        temporary_path.replace(path)
    return lock


def conftest(docs: list[dict], namespace: str) -> str:
    # Converting the whole render to an object containing a JSON array permits
    # cross-resource rules. Conftest splits a top-level JSON array into separate
    # inputs, so the wrapper is essential for missing/duplicate-object checks.
    with tempfile.TemporaryDirectory(prefix="gitops-policy-") as temporary:
        path = Path(temporary) / "input.json"
        path.write_text(json.dumps({"objects": docs}, allow_nan=False))
        return run([
            binary("conftest"), "test", str(path), "--policy", str(POLICY),
            "--data", str(POLICY / "lab.json"), "--namespace", namespace,
            "--fail-on-warn", "--no-color",
        ])


def kubeconform(text: str, cache: Path, version: str) -> str:
    with tempfile.TemporaryDirectory(prefix="gitops-schema-") as temporary:
        path = Path(temporary) / "rendered.yaml"
        path.write_text(text)
        location = str(cache.resolve() / "{{.ResourceKind}}{{.KindSuffix}}.json")
        return run([
            binary("kubeconform"), "-strict", "-summary", "-n", "2",
            "-kubernetes-version", version, "-schema-location", location, str(path),
        ])


def bootstrap_documents() -> list[dict]:
    """Render only public namespace/RBAC configuration, never runtime TLS data."""
    spec = importlib.util.spec_from_file_location("lab_bootstrap", ROOT / "bootstrap/render.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.namespace_documents() + module.workload_access()


def validate(workload: Path | None, project: Path, application: Path, cache: Path, *, offline=False) -> dict:
    if workload is None:
        rendered = run([binary("kubectl"), "kustomize", str(ROOT / "apps/version-demo")])
    else:
        rendered = workload.read_text()
    docs = parse_documents(rendered, "workload")
    gitops_docs = parse_documents(project.read_text(), "AppProject") + parse_documents(application.read_text(), "Application")
    lock = schema_files(cache, offline=offline)
    print(kubeconform(rendered, cache, lock["kubernetes_version"]))
    print(conftest(docs, "workload"))
    print(conftest(gitops_docs, "gitops"))
    public_bootstrap = bootstrap_documents()
    print(conftest(public_bootstrap, "bootstrap"))
    return {
        "scope": "static desired-state schema and policy; not runtime admission or RBAC proof",
        "workload_documents": len(docs), "gitops_documents": len(gitops_docs),
        "public_bootstrap_documents": len(public_bootstrap),
        "rendered_sha256": hashlib.sha256(rendered.encode()).hexdigest(),
        "kubernetes_version": lock["kubernetes_version"],
        "schema_registry_commit": lock["registry_commit"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workload", type=Path, help="validate an existing rendered YAML instead of rendering the lab")
    parser.add_argument("--project", type=Path, default=ROOT / "gitops/projects/portfolio.yaml")
    parser.add_argument("--application", type=Path, default=ROOT / "gitops/apps/version-demo.yaml")
    parser.add_argument("--schema-cache", type=Path, default=ROOT / "build/policy-schemas")
    parser.add_argument("--offline", action="store_true", help="require already checksum-verified cached schemas")
    parser.add_argument("--prepare-schemas-only", action="store_true")
    args = parser.parse_args()
    try:
        if args.prepare_schemas_only:
            schema_files(args.schema_cache, offline=args.offline)
            print("All three pinned schemas verified.")
        else:
            print(json.dumps(validate(args.workload, args.project, args.application, args.schema_cache, offline=args.offline), indent=2))
    except (ValidationError, OSError, json.JSONDecodeError) as error:
        print(f"Validation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

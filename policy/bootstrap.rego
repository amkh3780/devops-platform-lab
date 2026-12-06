package bootstrap

import rego.v1

# Only the public namespace/RBAC subset is input. Never feed platform.yaml's
# ephemeral TLS key into CI output or a policy failure report.
roles := [o | some o in input.objects; o.kind == "Role"]
bindings := [o | some o in input.objects; o.kind == "RoleBinding"]
namespaces := [o | some o in input.objects; o.kind == "Namespace"]
read_rules := {
	{"apiGroups": [""], "resources": ["services", "configmaps", "pods", "endpoints"], "verbs": ["get", "list", "watch"]},
	{"apiGroups": ["apps"], "resources": ["deployments", "replicasets"], "verbs": ["get", "list", "watch"]},
	{"apiGroups": ["discovery.k8s.io"], "resources": ["endpointslices"], "verbs": ["get", "list", "watch"]},
}

write_rules := {
	{"apiGroups": [""], "resources": ["services", "configmaps"], "verbs": ["create", "update", "patch", "delete"]},
	{"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["create", "update", "patch", "delete"]},
}

role_names := {"argocd-workload-controller", "argocd-workload-observer"}

valid_set if {
	count(input.objects) == 6
	count(roles) == 2
	count(bindings) == 2
	count(namespaces) == 2
	{r.metadata.name | some r in roles} == role_names
	{b.metadata.name | some b in bindings} == role_names
	{n.metadata.name | some n in namespaces} == {data.lab.namespace, data.lab.control_namespace}
}

deny contains "B001: bootstrap public subset must be exactly two namespaces and two Role/RoleBinding pairs" if {
	not valid_set
}

valid_role(r) if {
	r.apiVersion == "rbac.authorization.k8s.io/v1"
	r.metadata.namespace == data.lab.namespace
	r.metadata.name == "argocd-workload-controller"
	count(r.rules) == 5
	{rule | some rule in r.rules} == read_rules | write_rules
}

valid_role(r) if {
	r.apiVersion == "rbac.authorization.k8s.io/v1"
	r.metadata.namespace == data.lab.namespace
	r.metadata.name == "argocd-workload-observer"
	count(r.rules) == 3
	{rule | some rule in r.rules} == read_rules
}

deny contains "B002: controller writes only three workload kinds; observer and child resources are readonly" if {
	some role in roles
	not valid_role(role)
}

valid_binding(b) if {
	b.apiVersion == "rbac.authorization.k8s.io/v1"
	b.metadata.namespace == data.lab.namespace
	b.metadata.name == "argocd-workload-controller"
	b.roleRef == {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": b.metadata.name}
	b.subjects == [{"kind": "ServiceAccount", "name": "argocd-application-controller", "namespace": data.lab.control_namespace}]
}

valid_binding(b) if {
	b.apiVersion == "rbac.authorization.k8s.io/v1"
	b.metadata.namespace == data.lab.namespace
	b.metadata.name == "argocd-workload-observer"
	b.roleRef == {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": b.metadata.name}
	b.subjects == [{"kind": "ServiceAccount", "name": "argocd-server", "namespace": data.lab.control_namespace}]
}

deny contains "B003: bindings must use exact owned controller/observer service accounts and namespaced Roles" if {
	some binding in bindings
	not valid_binding(binding)
}

valid_namespace(n) if {
	n.apiVersion == "v1"
	n.metadata.name == data.lab.control_namespace
}

valid_namespace(n) if {
	n.apiVersion == "v1"
	n.metadata.name == data.lab.namespace
	labels := n.metadata.labels
	labels["pod-security.kubernetes.io/enforce"] == "restricted"
	labels["pod-security.kubernetes.io/enforce-version"] == "v1.34"
	labels["pod-security.kubernetes.io/audit"] == "restricted"
	labels["pod-security.kubernetes.io/audit-version"] == "v1.34"
	labels["pod-security.kubernetes.io/warn"] == "restricted"
	labels["pod-security.kubernetes.io/warn-version"] == "v1.34"
}

deny contains "B004: workload namespace must explicitly enforce restricted Pod Security at the tested API version" if {
	some namespace in namespaces
	not valid_namespace(namespace)
}

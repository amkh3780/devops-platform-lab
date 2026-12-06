package workload

import rego.v1

# This gate deliberately describes one small lab application, not a generic
# Kubernetes admission policy. Input is a complete rendered document array.
allowed_kinds := {"Deployment", "Service", "ConfigMap"}
objects(kind) := [o | some o in input.objects; o.kind == kind]
deployment := objects("Deployment")[0]
pod := deployment.spec.template.spec
containers := object.get(pod, "containers", [])

# Stable identifiers make each negative test assert the intended denial.
deny contains "W001: exactly one Deployment, Service and ConfigMap are required" if {
	some kind in allowed_kinds
	count(objects(kind)) != 1
}

deny contains "W002: only three namespaced lab workload objects are permitted" if {
	count(input.objects) != 3
}

deny contains "W002: only three namespaced lab workload objects are permitted" if {
	some o in input.objects
	not o.kind in allowed_kinds
}

deny contains "W003: every object must target the owned namespace" if {
	some o in input.objects
	object.get(object.get(o, "metadata", {}), "namespace", "") != data.lab.namespace
}

deny contains "W004: the Deployment must have exactly one replica and the lab identity" if {
	deployment.metadata.name != data.lab.name
}

deny contains "W004: the Deployment must have exactly one replica and the lab identity" if {
	object.get(deployment.spec, "replicas", 0) != 1
}

deny contains "W005: only the declared pod fields and one container are permitted" if {
	count(containers) != 1
}

deny contains "W005: only the declared pod fields and one container are permitted" if {
	some key in object.keys(pod)
	not key in {"containers", "volumes", "securityContext", "automountServiceAccountToken", "terminationGracePeriodSeconds", "enableServiceLinks"}
}

deny contains "W006: disable token automount and service environment links" if {
	object.get(pod, "automountServiceAccountToken", true) != false
}

deny contains "W006: disable token automount and service environment links" if {
	object.get(pod, "enableServiceLinks", true) != false
}

valid_pod_security if {
	s := object.get(pod, "securityContext", {})
	s.runAsNonRoot == true
	is_number(s.runAsUser)
	s.runAsUser > 0
	s.runAsGroup > 0
	s.seccompProfile.type == "RuntimeDefault"
	every key in object.keys(s) {
		key in {"runAsNonRoot", "runAsUser", "runAsGroup", "seccompProfile", "fsGroup", "fsGroupChangePolicy"}
	}
}

deny contains "W007: pod must run with a positive nonroot UID/GID and RuntimeDefault seccomp" if {
	not valid_pod_security
}

valid_container_security(c) if {
	s := object.get(c, "securityContext", {})
	s.allowPrivilegeEscalation == false
	s.readOnlyRootFilesystem == true
	object.get(s, "privileged", false) == false
	s.capabilities.drop == ["ALL"]
	object.get(s.capabilities, "add", []) == []
	every key in object.keys(s) {
		key in {"allowPrivilegeEscalation", "readOnlyRootFilesystem", "privileged", "capabilities"}
	}
}

deny contains "W008: containers need readonly rootfs, dropped capabilities and no privilege escalation" if {
	some c in containers
	not valid_container_security(c)
}

deny contains "W009: images must use an immutable lowercase sha256 digest" if {
	some c in containers
	not regex.match(`^[^\s@]+@sha256:[a-f0-9]{64}$`, object.get(c, "image", ""))
}

deny contains "W010: container fields cannot introduce secrets, injected environments or lifecycle commands" if {
	some c in containers
	some key in object.keys(c)
	not key in {"name", "image", "imagePullPolicy", "command", "args", "ports", "resources", "securityContext", "readinessProbe", "livenessProbe", "startupProbe", "volumeMounts", "terminationMessagePath", "terminationMessagePolicy"}
}

valid_resources(c) if {
	r := c.resources
	regex.match(`^[1-9][0-9]{0,2}m$`, r.requests.cpu)
	regex.match(`^[1-9][0-9]{0,2}m$`, r.limits.cpu)
	regex.match(`^[1-9][0-9]{0,2}Mi$`, r.requests.memory)
	regex.match(`^[1-9][0-9]{0,2}Mi$`, r.limits.memory)
	cpu_request := to_number(trim_suffix(r.requests.cpu, "m"))
	cpu_limit := to_number(trim_suffix(r.limits.cpu, "m"))
	memory_request := to_number(trim_suffix(r.requests.memory, "Mi"))
	memory_limit := to_number(trim_suffix(r.limits.memory, "Mi"))
	cpu_request <= cpu_limit
	cpu_limit <= 500
	memory_request <= memory_limit
	memory_limit <= 128
	object.keys(r) == {"requests", "limits"}
	object.keys(r.requests) == {"cpu", "memory"}
	object.keys(r.limits) == {"cpu", "memory"}
}

deny contains "W011: positive CPU/memory requests and bounded limits are required (500m/128Mi maximum)" if {
	some c in containers
	not valid_resources(c)
}

valid_probe(c, name, path) if {
	p := c[name]
	p.httpGet.path == path
	p.httpGet.port == "http"
	object.get(p.httpGet, "scheme", "HTTP") == "HTTP"
	object.get(p.httpGet, "host", "") == ""
	object.get(p.httpGet, "httpHeaders", []) == []
	every key in object.keys(p) {
		key in {"httpGet", "initialDelaySeconds", "periodSeconds", "timeoutSeconds", "successThreshold", "failureThreshold"}
	}
}

deny contains "W012: startup/liveness/readiness must probe the local HTTP health endpoints" if {
	some c in containers
	not valid_probe(c, "readinessProbe", "/readyz")
}

deny contains "W012: startup/liveness/readiness must probe the local HTTP health endpoints" if {
	some c in containers
	not valid_probe(c, "livenessProbe", "/healthz")
}

deny contains "W012: startup/liveness/readiness must probe the local HTTP health endpoints" if {
	some c in containers
	not valid_probe(c, "startupProbe", "/healthz")
}

deny contains "W013: containers must expose only named http port 8080/TCP" if {
	some c in containers
	object.get(c, "ports", []) != [{"name": "http", "containerPort": 8080, "protocol": "TCP"}]
}

valid_volumes if {
	count(pod.volumes) == 1
	v := pod.volumes[0]
	object.keys(v) == {"name", "configMap"}
	v.configMap.name == objects("ConfigMap")[0].metadata.name
	every c in containers {
		count(c.volumeMounts) == 1
		m := c.volumeMounts[0]
		m.name == v.name
		m.readOnly == true
		m.mountPath == "/app"
		object.keys(m) == {"name", "mountPath", "readOnly"}
	}
}

deny contains "W014: mount only the rendered ConfigMap readonly at /app; no hostPath/secret volume" if {
	not valid_volumes
}

valid_service if {
	s := objects("Service")[0]
	s.metadata.name == data.lab.name
	s.spec.type == "ClusterIP"
	object.get(s.spec, "externalIPs", []) == []
	object.get(s.spec, "loadBalancerIP", "") == ""
	object.get(s.spec, "externalName", "") == ""
	count(s.spec.selector) > 0
	every key, value in s.spec.selector {
		deployment.spec.template.metadata.labels[key] == value
	}
	deployment.spec.selector.matchLabels.app == data.lab.name
	deployment.spec.template.metadata.labels.app == data.lab.name
	s.spec.ports == [{"name": "http", "port": 8080, "targetPort": "http"}]
	every key in object.keys(s.spec) {
		key in {"type", "selector", "ports"}
	}
}

deny contains "W015: Service must select the Deployment on internal port 8080 only" if {
	not valid_service
}

valid_configmap if {
	c := objects("ConfigMap")[0]
	regex.match(`^version-demo-[a-z0-9]{10}$`, c.metadata.name)
	object.keys(c.data) == {"server.py", "version"}
	object.get(c, "binaryData", {}) == {}
	c.data.version in {"v1", "v2"}
}

deny contains "W016: require the hashed synthetic server/version ConfigMap" if {
	not valid_configmap
}

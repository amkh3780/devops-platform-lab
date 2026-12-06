package gitops

import rego.v1

projects := [o | some o in input.objects; o.kind == "AppProject"]
applications := [o | some o in input.objects; o.kind == "Application"]
project := projects[0]
application := applications[0]

deny contains "G001: exactly the lab AppProject and Application are required" if {
	count(input.objects) != 2
}

deny contains "G001: exactly the lab AppProject and Application are required" if {
	count(projects) != 1
}

deny contains "G001: exactly the lab AppProject and Application are required" if {
	count(applications) != 1
}

valid_project if {
	project.apiVersion == "argoproj.io/v1alpha1"
	project.metadata.name == data.lab.project
	project.metadata.namespace == data.lab.control_namespace
	s := project.spec
	s.sourceRepos == [data.lab.repository]
	s.destinations == [{"server": data.lab.destination, "namespace": data.lab.namespace}]
	s.clusterResourceWhitelist == []
	count(s.namespaceResourceWhitelist) == 3
	{r | some r in s.namespaceResourceWhitelist} == {
		{"group": "apps", "kind": "Deployment"},
		{"group": "", "kind": "Service"},
		{"group": "", "kind": "ConfigMap"},
	}
	every key in object.keys(s) {
		key in {"description", "sourceRepos", "destinations", "clusterResourceWhitelist", "namespaceResourceWhitelist"}
	}
}

deny contains "G002: AppProject must permit only the exact repo, destination and three workload kinds" if {
	not valid_project
}

valid_application if {
	application.apiVersion == "argoproj.io/v1alpha1"
	application.metadata.name == data.lab.name
	application.metadata.namespace == data.lab.control_namespace
	s := application.spec
	s.project == data.lab.project
	s.destination == {"server": data.lab.destination, "namespace": data.lab.namespace}
	s.source.repoURL == data.lab.repository
	s.source.path == data.lab.path

	# Runtime replay is allowed to select a real branch or commit. Shell parsing
	# is not used by this static gate or by the runtime harness.
	regex.match(`^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$`, s.source.targetRevision)
	object.keys(s.source) == {"repoURL", "targetRevision", "path"}
	every key in object.keys(s) {
		key in {"project", "source", "destination", "syncPolicy"}
	}
	automated := s.syncPolicy.automated
	automated.enabled == true
	automated.prune == true
	automated.selfHeal == true
	automated.allowEmpty == false
	object.keys(automated) == {"enabled", "prune", "selfHeal", "allowEmpty"}
	every key in object.keys(s.syncPolicy) {
		key in {"automated", "retry"}
	}
}

deny contains "G003: Application must stay within the project and owned Kustomize source with automatic reconciliation" if {
	not valid_application
}

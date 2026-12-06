# Change delivery

1. Open a focused issue with observable acceptance criteria.
2. Start a branch named `feat/<issue>-<topic>`, `fix/<issue>-<topic>` or `docs/<issue>-<topic>` from `main`.
3. Make small real commits describing each complete change. Keep actual author and committer dates. Never rewrite public history to manufacture activity.
4. Run publication, schema, OPA policy and negative tests before pushing. Runtime experiments use disposable owned resources and synthetic data only.
5. Push incremental changes and open a PR referencing the issue. Review the exact diff, security boundaries and required checks before merge.
6. Publish only verified results. Original UI screenshots must agree with the machine-readable acceptance report. A failed or unexecuted experiment is not a portfolio accomplishment.

Never commit credentials, private kubeconfigs, environment files, raw logs, runtime folders, state files or database dumps. Do not copy upstream ownership or imply production experience from a lab. Preserve attribution when reusing external tooling and follow official licenses.

The manual acceptance workflow is deliberately separate from fast PR checks: documentation-only changes should not launch duplicate clusters. Its `contents: read` token does not push code, publish packages or mutate other repositories.

![Tests](https://github.com/Netcracker/qubership-pde-operator/actions/workflows/run-tests.yml/badge.svg)
![Repo Size](https://img.shields.io/github/repo-size/Netcracker/qubership-pde-operator)

# qubership-pde-operator

Kubernetes control plane for [PDE](https://github.com/Netcracker/qubership-pipelines-declarative-executor) pipeline runs.

Accepts run requests via REST, spawns PDE workloads as Kubernetes Jobs, tracks lifecycle, and stores reports/artifacts.

- PDE Operator: [pde_operator](pde_operator/README.md)
- Full installation and configuration guide:
  [docs/installation/full_installation_guide.md](docs/installation/full_installation_guide.md)
- Authentication and RBAC: [docs/authentication.md](docs/authentication.md)
- Architecture and design notes: [docs/pde_operator.md](docs/pde_operator.md)
- Argo CD extension: [argocd_extension](argocd_extension/README.md)
- Operator Helm chart: [Operator chart](pde_operator/charts/pde-operator/README.md)
- Declarative run templates (GitLab-compatible syntax): [Syntax Guide](docs/declarative_run_templates_syntax.md)
- Connected git repositories: [docs/repositories.md](docs/repositories.md)
- Commit-trigger recipes (GitLab / GitHub): [docs/on_commit_trigger/README.md](docs/on_commit_trigger/README.md)
- Import samples: [import.yaml](docs/samples/import.yaml), [declarative_complex_sample.yaml](docs/samples/declarative_complex_sample.yaml)
- API docs: `/docs` on a running server; probes: `/health` (live), `/ready` (DB + schema)

## API auth

`/api/v1/*` requires authentication (`/health` and `/ready` stay open):

- **Admin Bearer** (`PDE_OPERATOR_API_ADMIN_TOKEN`) - full API (CI, scripts, `/docs`, MCP)
- **Job JWT** - minted per Job; that run’s deliveries/artifacts, parent `state` on retry, and `GET /runs/{id}/input`
- **Session cookie** (`pde_session`) - standalone UI login through the local admin account or OIDC SSO; reads allowed,
  mutations require write access. The Argo CD extension checks writes against the same writer allowlist.

See [docs/authentication.md](docs/authentication.md) for login setup, Keycloak configuration, RBAC, and troubleshooting.

## Security

Secrets are split by scope — nothing sensitive should live in Postgres, Job Pod specs, or profile `env_vars` by default.

| Scope                   | Mechanism                                                                                                                                                                                                                                                                                      |
|-------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **API**                 | Admin Bearer for operators/CI; session cookie for the standalone UI; per-run JWT for Job callbacks only (deliveries, artifacts, parent state on retry, run input fetch).                                                                                                                       |
| **Per-run params**      | `pipeline_vars_secure` and other start params are encrypted in MinIO (`{run_id}/input.json`) before the run row is written. Postgres stores `[MASKED]` for UI; Jobs fetch decrypted input via `GET /runs/{id}/input`.                                                                          |
| **Cluster / namespace** | Optional `{release}-external-secrets` Secret mounted as files in every Job (`/var/run/secrets/pde-external`). Entrypoint loads keys into env and can build SOPS-encrypted `CUSTOM_GLOBAL_CONFIG_MOUNTED_SECRETS` for PDE AtlasConfig. Keys are not declared on the Pod `env` / `envFrom` spec. |

**Practical rules:** put shared secrets (registry tokens, API keys) in the external-secrets mount; put per-run secrets in `pipeline_vars_secure` at create time; do not treat profile or run `env_vars` as a secrets store. Run input encryption uses `PDE_OPERATOR_RUN_INPUT_ENCRYPTION_KEY`.

## MCP

Streamable HTTP at `/api/v1/mcp/` (same admin Bearer). Tools: list/get/create/cancel/retry runs, get log,
schedule list/get (schedules are read-only over MCP; change them via the API or Dev UI).
Resources: `pde://lifecycle`, `pde://pipeline-inputs`, `pde://profiles`, `pde://run-templates`, `pde://schedules`.
Prompt: `investigate_run`.

## Metrics

`GET /metrics` (unauthenticated): `pde_operator_runs_queued`, `pde_operator_runs_in_progress`, `pde_operator_runs_total`.

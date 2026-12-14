# qubership-pde-operator

Kubernetes control plane for PDE pipeline runs.

See the repository root [README.md](../README.md) for repository overview and links, and
[Authentication](../docs/authentication.md) for login, OIDC, and RBAC setup.

## Requirements

- Python 3.13+
- [uv](https://docs.astral.sh/uv/)

## Configuration

Env prefix: `PDE_OPERATOR_`.

| Variable                                                                                      | Default                                                              | Description                                                            |
|-----------------------------------------------------------------------------------------------|----------------------------------------------------------------------|------------------------------------------------------------------------|
| `HOST` / `PORT`                                                                               | `0.0.0.0` / `8000`                                                   | Bind address                                                           |
| `API_PREFIX`                                                                                  | `/api/v1`                                                            | REST and auth route prefix                                             |
| `KEEP_ALIVE_TIMEOUT_SECONDS`                                                                  | `30`                                                                 | Uvicorn keep-alive timeout                                             |
| `LOG_LEVEL`                                                                                   | `INFO`                                                               | App logger                                                             |
| `UI_ENABLED`                                                                                  | `true`                                                               | Dev UI at `/ui`                                                        |
| `API_ADMIN_TOKEN`                                                                             | _(generated)_                                                        | Admin Bearer                                                           |
| `JOB_TOKEN_SIGNING_KEY`                                                                       | _(generated)_                                                        | HMAC for Job JWTs                                                      |
| `JOB_TOKEN_TTL_SECONDS`                                                                       | `172800`                                                             | Job JWT lifetime                                                       |
| `RUN_INPUT_ENCRYPTION_KEY`                                                                    | _(generated)_                                                        | Run input encryption secret                                            |
| `AUTH_LOCAL_ADMIN_ENABLED`                                                                    | `true`                                                               | Enable local admin login (disable for IdP-only deployments)            |
| `AUTH_LOCAL_ADMIN_USERNAME`                                                                   | `admin`                                                              | UI login username                                                      |
| `AUTH_LOCAL_ADMIN_PASSWORD`                                                                   | _(generated)_                                                        | Plaintext UI login password; hashed at startup when enabled            |
| `SESSION_SIGNING_KEY`                                                                         | _(generated)_                                                        | HS256 key for session cookies                                          |
| `SESSION_TTL_SECONDS`                                                                         | `28800`                                                              | Session cookie lifetime (seconds)                                      |
| `SESSION_COOKIE_SECURE`                                                                       | `false`                                                              | `Secure` flag on the session cookie (enable behind TLS)                |
| `PUBLIC_URL`                                                                                  | _(empty)_                                                            | External base URL; OIDC callback base and CSRF origin baseline         |
| `AUTH_OIDC_ENABLED`                                                                           | `false`                                                              | Enable OIDC SSO on the login view                                      |
| `OIDC_ISSUER`                                                                                 | _(empty)_                                                            | OIDC issuer URL (discovery root)                                       |
| `OIDC_CLIENT_ID`                                                                              | _(empty)_                                                            | Confidential client ID                                                 |
| `OIDC_CLIENT_SECRET`                                                                          | _(empty)_                                                            | Confidential client secret                                             |
| `OIDC_SCOPES`                                                                                 | `openid profile email`                                               | Requested scopes                                                       |
| `OIDC_USERNAME_CLAIM`                                                                         | `preferred_username`                                                 | Session username claim                                                 |
| `OIDC_GROUPS_CLAIM`                                                                           | `groups`                                                             | Group membership claim                                                 |
| `RBAC_WRITE_USERS` / `RBAC_WRITE_GROUPS`                                                      | _(empty)_                                                            | Comma-separated writer allowlist (OIDC sessions and Argo CD extension) |
| `DATABASE_URL`                                                                                | `postgresql+asyncpg://pde:pde@localhost:5432/pde_operator`           | Postgres                                                               |
| `EXECUTION_URL_BASE`                                                                          | `http://localhost:8000`                                              | Human-facing run URL base                                              |
| `OPERATOR_BASE_URL`                                                                           | `http://host.minikube.internal:8000`                                 | URL pods use to reach operator                                         |
| `K8S_NAMESPACE`                                                                               | `pde-system`                                                         | Job namespace                                                          |
| `K8S_JOB_TTL_SECONDS`                                                                         | `60`                                                                 | Job TTL after finish                                                   |
| `K8S_JOB_CREATION_ENABLED`                                                                    | `true`                                                               | Allow creating Jobs                                                    |
| `K8S_JOB_RESOURCES`                                                                           | `100m`/`128Mi` requests, `500m`/`512Mi` limits                       | Default Job resources (JSON)                                           |
| `MAX_CONCURRENT_RUNS`                                                                         | `8`                                                                  | Queue cap; `<=0` = unlimited                                           |
| `QUEUE_ENABLED` / `QUEUE_POLL_SECONDS`                                                        | `true` / `5`                                                         | FIFO queue worker                                                      |
| `RECONCILER_ENABLED` / `RECONCILER_INTERVAL_SECONDS` / `RECONCILER_STUCK_TIMEOUT_SECONDS`     | `true` / `30` / `300`                                                | Job run reconciler                                                     |
| `CANCEL_GRACE_SECONDS`                                                                        | `60`                                                                 | SIGINT then hard-stop                                                  |
| `PDE_DEFAULT_IMAGE`                                                                           | `ghcr.io/netcracker/qubership-pipelines-declarative-executor:v2.2.3` | Seeded `default` profile image                                         |
| `PDE_DELIVERY_STATUS_INTERVAL` / `PDE_DELIVERY_REPORT_INTERVAL` / `PDE_DELIVERY_LOG_INTERVAL` | `5` / `15` / `15`                                                    | PDE `STATUS`/`REPORT`/`LOG` delivery (seconds)                         |
| `RETENTION_ENABLED` / `RETENTION_DAYS` / `RETENTION_CRON`                                     | `true` / `30` / `0 0 * * *`                                          | Retention cleanup                                                      |
| `SCHEDULES_ENABLED` / `SCHEDULES_POLL_SECONDS`                                                | `true` / `10`                                                        | CRON scheduled-run runner                                              |
| `SCHEDULES_MISSED_GRACE_SECONDS`                                                              | `120`                                                                | Overdue beyond this = missed fire                                      |
| `SCHEDULES_MIN_INTERVAL_SECONDS`                                                              | `60`                                                                 | Reject crons firing more often than this                               |
| `SCHEDULES_BATCH_SIZE`                                                                        | `20`                                                                 | Due schedules claimed per poll tick                                    |
| `MINIO_ENABLED` / `MINIO_ENDPOINT`                                                            | `true` / `http://localhost:9000`                                     | Artifact store                                                         |
| `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY`                                                       | `pde` / `pdepdepde`                                                  | Artifact store credentials                                             |
| `MINIO_BUCKET` / `MINIO_REGION`                                                               | `pde-artifacts` / `us-east-1`                                        | Artifact bucket and region                                             |
| `EXTERNAL_SECRETS_NAME` / `EXTERNAL_SECRETS_MOUNT_PATH`                                       | `pde-operator-external-secrets` / `/var/run/secrets/pde-external`    | Optional Job external secrets                                          |
| `JOB_RUNTIME_CONFIGMAP_NAME` / `JOB_RUNTIME_MOUNT_PATH`                                       | `pde-operator-job-runtime` / `/opt/pde-operator/job-runtime`         | Job entrypoint ConfigMap                                               |

Full names are `PDE_OPERATOR_<Variable>` (e.g. `PDE_OPERATOR_DATABASE_URL`). Auth, OIDC, and RBAC behavior is
described in [docs/authentication.md](../docs/authentication.md).

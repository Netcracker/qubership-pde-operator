# PDE Operator Helm chart

Deploys the operator plus optional in-chart **Postgres** and **MinIO**.

```bash
# from the repository root
docker build -f pde_operator/Dockerfile -t pde-operator:<tag> .
helm upgrade --install pde-operator pde_operator/charts/pde-operator -n pde-system --create-namespace \
  --set fullnameOverride=pde-operator \
  --set image.tag=<tag>
```

Leaving an auth secret empty (`auth.apiAdminToken`, `auth.jobTokenSigningKey`, `auth.runInputEncryptionKey`,
`auth.sessionSigningKey`, and `auth.local.adminPassword` while `auth.local.enabled` is true) generates a random value on
first install and reuses it from the release Secret via Helm `lookup` on upgrade. Set a value explicitly to use your
own. When you render the chart without cluster lookup (`helm template`, Argo CD), pass stable values or generated
secrets change on each render.

Local admin login, OIDC SSO, Keycloak setup, and the writer allowlist (`auth.rbac.writeUsers` / `auth.rbac.writeGroups`,
shared with the Argo CD extension backend) are documented in [docs/authentication.md](../../../docs/authentication.md).
Full value list with defaults: [values.yaml](values.yaml).

Expected release namespace is **`pde-system`** (`-n pde-system --create-namespace`, or Argo `destination.namespace`). Helm has no `values.yaml` default for that.

When `dbInit.enabled` (default), an init container runs `pde-operator-init-db` before the operator starts. Probes: `/health` (live), `/ready` (Postgres + `runs` table).

| Value                                            | Default                           | Purpose                                                                        |
|--------------------------------------------------|-----------------------------------|--------------------------------------------------------------------------------|
| `ui.enabled`                                     | `true`                            | Dev UI at `/ui`                                                                |
| `dbInit.enabled`                                 | `true`                            | Schema init container                                                          |
| `postgres.enabled`                               | `true`                            | In-chart Postgres                                                              |
| `minio.enabled`                                  | `true`                            | In-chart MinIO + bucket Job                                                    |
| `operator.schedulesEnabled`                      | `true`                            | In-process runner that fires CRON scheduled runs                               |
| `image.*`                                        | `ghcr.io/netcracker/pde-operator` | Container image                                                                |
| `auth.apiAdminToken` / `auth.jobTokenSigningKey` | empty -> generate                 | Admin Bearer / Job JWT HMAC key; stable if set explicitly                      |
| `auth.runInputEncryptionKey`                     | empty -> generate                 | Any secret string; operator derives the Fernet key for encrypted run input     |
| `auth.sessionSigningKey`                         | empty -> generate                 | Signs session cookies; stable if set explicitly                                |
| `auth.sessionTtlSeconds`                         | `28800`                           | Session cookie lifetime in seconds                                             |
| `auth.sessionCookieSecure`                       | `false`                           | `Secure` flag on the session cookie; set true when the UI is served over HTTPS |
| `auth.local.enabled`                             | `true`                            | Enable local admin login; disable for IdP-only deployments                     |
| `auth.local.adminUsername`                       | `admin`                           | UI login username                                                              |
| `auth.local.adminPassword`                       | empty -> generate                 | UI login password (generated when local admin is enabled)                      |
| `auth.oidc.enabled`                              | `false`                           | Enable OIDC SSO on the login view                                              |
| `auth.oidc.issuer`                               | required if enabled               | OIDC issuer URL (discovery root)                                               |
| `auth.oidc.clientId`                             | required if enabled               | Confidential client ID                                                         |
| `auth.oidc.clientSecret`                         | required if enabled               | Client secret; stored in the Secret                                            |
| `auth.oidc.scopes`                               | `openid profile email`            | Requested scopes                                                               |
| `auth.oidc.usernameClaim`                        | `preferred_username`              | Claim used as the session username                                             |
| `auth.oidc.groupsClaim`                          | `groups`                          | Claim read for group membership                                                |
| `auth.rbac.writeUsers` / `auth.rbac.writeGroups` | `""`                              | Comma-separated writer allowlist for OIDC sessions and the Argo CD extension   |
| `operator.publicUrl`                             | empty -> request origin           | External base URL; OIDC callback base and CSRF origin baseline behind TLS      |
| `rbac.listClusterNamespaces`                     | `true`                            | ClusterRole to list namespaces for declarative enum provider                   |
| `externalSecrets.create`                         | `true`                            | Chart creates empty `{fullname}-external-secrets` (set false if ESO owns it)   |
| `externalSecrets.mountPath`                      | `/var/run/secrets/pde-external`   | Job mount path; Secret is optional if missing                                  |
| `jobRuntime.mountPath`                           | `/opt/pde-operator/job-runtime`   | ConfigMap-mounted `job-entrypoint.py` for PDE Jobs                             |
| `gitRepositories.repositories`                   | `{}`                              | Connected git repositories rendered as `pde.secret-type: repository` Secrets   |
| `gitRepositories.credentialTemplates`            | `{}`                              | Shared repo credentials rendered as `pde.secret-type: repo-creds` Secrets      |

External Secret keys for mounted AtlasConfig: include `SOPS_AGE_KEY` and `SOPS_AGE_RECIPIENTS` plus your secret values.

**External Postgres / MinIO:** set `postgres.enabled=false` / `minio.enabled=false` and fill `*.external.*`.

**No schema init:** `--set dbInit.enabled=false` and run `pde-operator-init-db` yourself before the pod can become Ready.

Jobs are created in the release namespace by default (`operator.k8sNamespace` empty).

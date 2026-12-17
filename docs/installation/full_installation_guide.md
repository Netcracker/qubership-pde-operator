# PDE Operator installation and configuration guide

This guide covers two installation shapes:

- **Helm**: install the chart with `helm upgrade --install`, keeping values in a local file.
- **Argo CD**: install the chart with an Argo CD Application that reads the chart from this repository and the values
  from your own Git repository.

Choose **Argo CD** to manage the operator as an Application. Choose **Helm** to install it outside Argo CD; if you also
plan to use the Argo CD plugin, you still need an existing Argo CD Application as the plugin's anchor (section 7).

The operator can serve API-only, the standalone UI, the Argo CD plugin, or both UI surfaces; see
[Scenarios](#scenarios) for the values and sections each deployment needs.

Placeholders used below: `pde.example.com` (your operator URL), `pde-config` (your GitOps repository),
`<release-tag>` (the operator release to install), and `keycloak.example.com` / `registry.example.com` (your own
services).

Contents:

- [Prerequisites](#prerequisites)
- [Scenarios](#scenarios)
- [1. Prepare values](#1-prepare-values)
- [2. Install PDE Operator](#2-install-pde-operator)
- [3. Optional: Expose PDE Operator (ingress and TLS)](#3-optional-expose-pde-operator-ingress-and-tls)
- [4. Optional: Configure standalone UI authentication and IdP](#4-optional-configure-standalone-ui-authentication-and-idp)
- [5. Seed the catalog (first-time config import)](#5-seed-the-catalog-first-time-config-import)
- [6. Customize the PDE executor image](#6-customize-the-pde-executor-image)
- [7. Optional: Argo CD plugin setup (with IdP and RBAC)](#7-optional-argo-cd-plugin-setup-with-idp-and-rbac)
- [8. Verification checklist](#8-verification-checklist)

Related references:

- Authentication, Keycloak setup, and troubleshooting: [authentication.md](../authentication.md)
- Operator settings (environment variables) and chart values:
  [operator README](../../pde_operator/README.md), [operator chart README](../../pde_operator/charts/pde-operator/README.md)
- Argo CD extension details and Argo patches: [argocd_extension/README.md](../../argocd_extension/README.md)
- Import document samples: [import.yaml](../samples/import.yaml)

## Prerequisites

- A Kubernetes cluster where you can create namespaces, Deployments, Services, ConfigMaps, Secrets, and Jobs.
- `helm` 3 and `kubectl` for the Helm path; Argo CD (2.6+ for multi-source Applications) for the Argo CD path.
- Container images pullable by the cluster nodes: operator `ghcr.io/netcracker/pde-operator`, executor
  `ghcr.io/netcracker/qubership-pipelines-declarative-executor`, and for the plugin
  `ghcr.io/netcracker/pde-argo-extension-backend` and `ghcr.io/netcracker/pde-argo-extension-ui`. The charts do not
  expose `imagePullSecrets` (see section 6).
- Optional: an external PostgreSQL database, an S3-compatible artifact store (MinIO), an OIDC provider (Keycloak in the
  examples), and an existing Argo CD installation with SSO for the plugin.

Namespaces used below: `pde-system` for the operator and its Jobs, `argocd` for Argo CD and the extension.

## Scenarios

Choose the UI surface you need; the REST API and `ui.enabled` are independent from the Argo CD plugin.

| Scenario                       | `ui.enabled`     | Standalone auth (section 4) | Argo CD plugin (section 7) |
|--------------------------------|------------------|-----------------------------|----------------------------|
| API only                       | `false`          | not needed                  | not used                   |
| Standalone UI                  | `true` (default) | local admin and/or OIDC     | not used                   |
| Standalone UI + Argo CD plugin | `true`           | local admin and/or OIDC     | configured                 |
| Argo CD plugin only            | `false`          | not needed                  | configured                 |

- **API only:** set `ui.enabled: false` and `auth.local.enabled: false`. Clients use the Admin Bearer token
  (`api-admin-token`) against `/api/v1/*` and MCP. The standalone UI, local admin login, and OIDC SSO are skipped.
  OIDC in this operator is a browser authorization-code flow that sets the `pde_session` cookie and does not issue
  Bearer tokens; scripts and CI use the Admin Bearer token instead.
- **Standalone UI:** keep `ui.enabled: true` (default), configure section 4 (local admin and/or OIDC), and expose the
  UI/API (section 3).
- **Argo CD plugin (with or without standalone UI):** configure section 7. The extension has its own UI served through
  Argo CD and calls the operator API with the Admin Bearer token, so standalone UI login is not required; use
  `ui.enabled: false` and `auth.local.enabled: false` for plugin-only deployments.

## 1. Prepare values

Create a values file with the settings for your deployment. Keep the full value reference in
[pde_operator/charts/pde-operator/values.yaml](../../pde_operator/charts/pde-operator/values.yaml) handy; only
overrides belong in your file.

```yaml
fullnameOverride: pde-operator

image:
  repository: ghcr.io/netcracker/pde-operator
  tag: "<release-tag>"                # pin a release tag instead of "latest"

operator:
  publicUrl: "https://pde.example.com" # browser-facing base URL; also used for OIDC redirect and CSRF checks
  pdeDefaultImage: "ghcr.io/netcracker/qubership-pipelines-declarative-executor:v2.2.3" # used in default profile on first init

auth:
  apiAdminToken: "<openssl rand -hex 24>"
  jobTokenSigningKey: "<openssl rand -hex 32>"
  runInputEncryptionKey: "<openssl rand -hex 32>"
  sessionSigningKey: "<openssl rand -hex 32>"
  sessionCookieSecure: true            # false when the UI is served over plain HTTP
  local:
    enabled: true                      # false for an IdP-only deployment
    adminUsername: admin
    adminPassword: "<openssl rand -hex 24>"
  rbac:
    writeUsers: ""
    writeGroups: ""
```

**Secret stability.** Keep each auth secret stable across installs. The chart generates random values for empty auth
secrets on a live `helm install` and reuses them from the chart's `pde-operator` Secret (named by `fullnameOverride`)
via Helm `lookup` on upgrade. `lookup` does not run under `helm template` or Argo CD, so set all auth secrets
explicitly in your values there; otherwise they change on every render. See the
[operator chart README](../../pde_operator/charts/pde-operator/README.md) for the full secret handling rules.

**External data stores.** The chart deploys in-chart PostgreSQL and MinIO by default. To use external instances:

```yaml
postgres:
  enabled: false
  external:
    host: postgres.example.com
    port: 5432
    username: pde
    password: "<postgres-password>"
    database: pde_operator

minio:
  enabled: false
  external:
    endpoint: "https://minio.example.com"
    accessKey: "<minio-access-key>"
    secretKey: "<minio-secret-key>"
    bucket: pde-artifacts
```

`dbInit.enabled` (default `true`) runs the `pde-operator-init-db` init container, which creates the schema and seeds the
`default` profile from `operator.pdeDefaultImage`. Set it to `false` only if you run `pde-operator-init-db` yourself.

## 2. Install PDE Operator

### Option A: Helm

Clone the repository at the release you want to install, then install the chart:

```bash
git clone --branch <release-tag> https://github.com/Netcracker/qubership-pde-operator.git
helm upgrade --install pde-operator ./qubership-pde-operator/pde_operator/charts/pde-operator \
  -n pde-system --create-namespace \
  -f values.yaml
```

Wait for the rollout and read the initial credentials:

```bash
kubectl -n pde-system rollout status deploy/pde-operator

# Admin Bearer token (CI, scripts, /docs, MCP)
kubectl -n pde-system get secret pde-operator \
  -o jsonpath='{.data.api-admin-token}' | base64 -d; echo

# Local admin UI password
kubectl -n pde-system get secret pde-operator \
  -o jsonpath='{.data.local-admin-password}' | base64 -d; echo
```

### Option B: Argo CD

Keep the chart in this repository and your values (and optional encrypted secrets) in your own Git repository. A
typical layout:

```text
pde-config/
  apps/
    pde-operator.yaml
    pde-argo-extension.yaml
  values/
    pde-operator.yaml
    pde-argo-extension.yaml
```

Create the operator Application. The second source has `ref: values`; it is not deployed, it only lets the chart source
read `$values/...` files.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: pde-operator
  namespace: argocd
spec:
  project: default
  destination:
    server: https://kubernetes.default.svc
    namespace: pde-system
  sources:
    - repoURL: https://github.com/Netcracker/qubership-pde-operator.git
      targetRevision: "<release-tag>"          # pin a tag
      path: pde_operator/charts/pde-operator
      helm:
        valueFiles:
          - $values/values/pde-operator.yaml
    - repoURL: https://git.example.com/team/pde-config.git
      targetRevision: main
      ref: values
  syncPolicy:
    syncOptions:
      - CreateNamespace=true
```

Notes:

- Pin `targetRevision` to a release tag or commit; do not track `main` for production deployments.
- Put all auth secrets into `values/pde-operator.yaml` as described in section 1 (encrypt them at render time with an
  Argo CD config-management plugin if needed).
- The Application `metadata.name` (`pde-operator`), `metadata.namespace` (`argocd`), and `spec.project` (`default`)
  make this Application the plugin's default **anchor Application**; see section 7 if you change them.
- Argo CD < 2.6 without multi-source support: fork or vendor the chart directory into your own Git repository together
  with the values file and point the Application's single source at that path instead.

## 3. Optional: Expose PDE Operator (ingress and TLS)

Skip this section when every client reaches the operator from inside the cluster and no browser-facing UI is needed.

The standalone UI (`/ui`) and API (`/api/v1`) are served by the same operator Service (`pde-operator:8000` in
`pde-system`) and must share one browser origin. Set `operator.publicUrl` to the exact URL users open in the browser,
including scheme; behind HTTPS also set `auth.sessionCookieSecure: true`.

Example `ingress-nginx` resource:

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: pde-operator
  namespace: pde-system
spec:
  ingressClassName: nginx
  tls:
    - hosts:
        - pde.example.com
      secretName: pde-operator-tls
  rules:
    - host: pde.example.com
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: pde-operator
                port:
                  number: 8000
```

Create the TLS Secret with your certificate provider (for example cert-manager or a pre-created Secret). For plain
HTTP, omit the `tls` block, use an `http://` `operator.publicUrl`, and set `auth.sessionCookieSecure: false`. Increase
the ingress proxy body-size and timeout limits if your defaults are too small for artifact uploads or long log streams.

The chart does not restart the operator Deployment when only the ConfigMap changes. After changing values that land in
the ConfigMap (`operator.publicUrl`, `operator.pdeDefaultImage`, OIDC/RBAC settings, and similar), apply the update and
restart the deployment:

```bash
kubectl -n pde-system rollout restart deploy/pde-operator
```

Without an ingress, you can temporarily reach the API with `kubectl -n pde-system port-forward svc/pde-operator 8000:8000`.

Verify the operator before continuing, using your ingress URL (or `http://localhost:8000` with port-forward):

```bash
curl -fsS https://pde.example.com/health
curl -fsS https://pde.example.com/ready
```

## 4. Optional: Configure standalone UI authentication and IdP

This section applies when `ui.enabled: true`. For API-only or plugin-only installations skip it and set
`auth.local.enabled: false`.

Start with the local admin from section 2 for immediate access; add OIDC for your users. Full details and
troubleshooting are in [authentication.md](../authentication.md).

- **Local admin only:** keep `auth.local.enabled: true`; sign in with `auth.local.adminUsername` and the
  password from the `local-admin-password` Secret.
- **Local admin + OIDC:** add the OIDC settings below; the local account stays as break-glass.
- **OIDC only:** set `auth.local.enabled: false`. The login view still shows the local form but rejects every local
  login with `401 invalid_credentials`.

### Configure Keycloak

Follow [authentication.md](../authentication.md#configuring-keycloak) for the full Keycloak walkthrough. For this
deployment:

1. Create a confidential client (Client authentication **On**, Standard flow **On**) with Client ID `pde-operator` (or
   your own ID) and Valid redirect URI `<operator.publicUrl>/api/v1/auth/callback`, here
   `https://pde.example.com/api/v1/auth/callback`. Set Advanced -> Proof Key for Code Exchange Code Challenge Method to
   `S256`. The URI must match exactly, including `http` vs `https` and port.
2. Add the `groups` claim: attach the built-in `groups` client scope or create a Group Membership mapper (Token Claim
   Name `groups`, **Full group path: Off**, added to the ID token and UserInfo). If the scope is optional in your
   Keycloak version, include `groups` in `auth.oidc.scopes` below.
3. Create groups (for example `pde-writers`) and users, and assign writers to `pde-writers`.
4. Copy the client secret and add the OIDC settings under `auth` in the operator values, keeping `operator.publicUrl`
   and `auth.local.enabled` from section 1:

```yaml
auth:
  oidc:
    enabled: true
    issuer: "https://keycloak.example.com/realms/pde"
    clientId: "pde-operator"
    clientSecret: "<client-secret>"
    scopes: "openid profile email"              # add "groups" if the groups scope is optional
    usernameClaim: preferred_username
    groupsClaim: groups
  rbac:
    writeUsers: "alice,bob"                     # comma-separated usernames allowed to mutate runs
    writeGroups: "pde-writers"                  # comma-separated groups allowed to mutate runs
```

Apply the values (Helm upgrade or Argo CD sync), restart the operator as in section 3, and wait for the rollout:

```bash
kubectl -n pde-system rollout status deploy/pde-operator
```

Verify:

1. Open `https://pde.example.com/ui/` and click **Sign in with IdP**.
2. `GET https://pde.example.com/api/v1/auth/me` (with the browser session) returns
   `{"username":"alice","canWrite":true,"provider":"oidc"}` for a writer and `canWrite: false` for a viewer.
3. A viewer's mutating request returns `403 write_forbidden`; a writer's mutating request is accepted.

The same `auth.rbac.writeUsers` / `auth.rbac.writeGroups` allowlist serves the Argo CD extension backend in section 7.
OIDC sessions snapshot `canWrite` at login; sign out and back in after changing the allowlist.

## 5. Seed the catalog (first-time config import)

On first database initialization the operator seeds the protected `default` profile from `operator.pdeDefaultImage`,
default Job resources, and default executor env vars. Populate run templates, additional profiles, and schedules from a
multi-document YAML import file; [import.yaml](../samples/import.yaml) is a complete example and
[declarative_complex_sample.yaml](../samples/declarative_complex_sample.yaml) shows a declarative template.

Supported documents:

| Document             | Behavior                                                                                                                                                          |
|----------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Profile`            | Upserted by `id`. `default` is protected from deletion and is kept (and updated if present) in `replace` mode. Contains `pde_image`, `env_vars`, and `resources`. |
| `SimpleRunTemplate`  | Added as a new run template. Repeated `merge` imports add duplicates, so keep the file as the source of truth or use `replace`.                                   |
| Declarative template | A document with a `.ui-variables` block (see the declarative sample). A `kind: DeclarativeRunTemplate` document without `.ui-variables` is skipped.               |
| `ScheduledRun`       | Upserted by `id` (or created when absent). `replace` deletes all existing schedules and their stored input first.                                                 |
| Unknown kind         | Skipped with a warning in the operator log.                                                                                                                       |

Two import modes:

- **Merge** - upserts profiles, adds templates, upserts schedules; existing non-default profiles and unmatched templates
  are left untouched.
- **Replace all** - deletes all templates, non-default profiles, and all schedules (including their stored encrypted
  input), then applies the file; the `default` profile is kept from deletion and updated if the file includes it.

### From the UI

1. Sign in to `/ui/` as a writer (local admin or an OIDC user on the write allowlist). For the Argo CD plugin, use an
   Argo CD writer account.
2. Open **Settings -> Config import**.
3. Choose **Merge** for an additive update, or **Replace all & load** for a clean replacement. Replace asks for
   confirmation because it removes existing templates, non-default profiles, and schedules.
4. Check **Catalog** for the imported run templates and **Profiles** for profiles. Viewing or editing profiles and
   editing templates in the UI requires **Admin Mode** enabled in Settings (writers only).

### From the API or CI

```bash
curl -fsS -X POST "https://pde.example.com/api/v1/manage/config/import" \
  -H "Authorization: Bearer $PDE_ADMIN_TOKEN" \
  -F "file=@docs/samples/import.yaml" \
  -F "mode=merge"
```

Use `mode=replace` for the destructive mode. The endpoint returns `200` on success and `400` with the validation message
when a document fails schema or semantic validation. Use the admin Bearer token for automation; UI users authenticate
with their session instead.

## 6. Customize the PDE executor image

### Changing the default profile image

`operator.pdeDefaultImage` seeds the `default` profile only when the database is first initialized and the `default`
profile does not exist. Changing the chart value later does not update an existing `default` profile. To change the
image used by new runs on an existing installation, update the `default` profile explicitly:

- **UI:** enable **Admin Mode** (Settings, writer), open **Profiles**, edit `default`, and set its `pde_image`.
- **Config import:** import a `Profile` document (merge mode upserts by `id`):

  ```yaml
  apiVersion: v1
  kind: Profile
  id: default
  pde_image: registry.example.com/pde/executor:1.2.3
  env_vars:
    PIPELINES_DECLARATIVE_EXECUTOR_FAIL_ON_MISSING_SOPS: "false"
    PIPELINES_DECLARATIVE_EXECUTOR_ENCRYPT_OUTPUT_SECURE_PARAMS: "false"
  resources:
    requests:
      cpu: 100m
      memory: 128Mi
    limits:
      cpu: 500m
      memory: 512Mi
  ```

- **API:** `PUT /api/v1/profiles/default` replaces the profile (`pde_image`, `env_vars`, `resources`).

## 7. Optional: Argo CD plugin setup (with IdP and RBAC)

Prerequisite: an existing Argo CD installation with your SSO (for example Keycloak) configured. Argo CD setup itself is
not covered here; the plugin uses Argo CD's authenticated user session and forwards it to the extension backend. The
same Keycloak client can serve Argo CD and the standalone PDE UI by registering both redirect URIs, or use separate
clients if you prefer.

### Anchor Application and your custom repo

Argo CD proxy extensions are scoped to an existing Argo CD Application: every plugin request sends the **anchor
Application** in the `Argocd-Application-Name` (`<application-namespace>:<application-name>`) and
`Argocd-Project-Name` headers, and Argo CD checks `applications, get` on that Application plus `extensions, invoke` on
the extension. See [argocd_extension/README.md](../../argocd_extension/README.md) for the full header and RBAC rules.

- If you followed option B above, the `pde-operator` Application in namespace `argocd`, project `default`, is already
  the anchor: the extension defaults `ui.config.application: argocd:pde-operator` and `ui.config.project: default`
  match it.
- If you installed the operator with Helm (no Argo CD Application exists), or your operator Application has another
  name/namespace/project, pick any existing Argo CD Application your PDE users can read as the anchor (it must exist in
  Argo CD). Set `ui.config.application` to `<application-namespace>:<application-name>` (normally `argocd:<name>`, not
  the project), `ui.config.project` to `<project-name>`, and keep the `applications, get` RBAC object in sync as
  `<project-name>/<application-name>`.

If you use Argo CD to install the extension, add an Application for it in your custom repo as well:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: pde-argo-extension
  namespace: argocd
spec:
  project: default
  destination:
    server: https://kubernetes.default.svc
    namespace: argocd
  sources:
    - repoURL: https://github.com/Netcracker/qubership-pde-operator.git
      targetRevision: "<release-tag>"
      path: argocd_extension/charts/pde-argo-extension
      helm:
        valueFiles:
          - $values/values/pde-argo-extension.yaml
    - repoURL: https://git.example.com/team/pde-config.git
      targetRevision: main
      ref: values
```

Extension values example (`values/pde-argo-extension.yaml`):

```yaml
fullnameOverride: pde-argo-extension

argocd:
  namespace: argocd

backend:
  operatorBaseUrl: http://pde-operator.pde-system.svc:8000
  operatorApiToken: "<value of pde-operator Secret key api-admin-token>"
  rbacCacheTtlSeconds: 300

ui:
  config:
    project: default
    application: argocd:pde-operator
```

Read the operator token with:

```bash
kubectl -n pde-system get secret pde-operator -o jsonpath='{.data.api-admin-token}' | base64 -d; echo
```

`backend.operatorApiToken` must match that value. Under Argo CD rendering the chart cannot look it up, so set it
explicitly (or inject it from your secret management workflow). If you change the operator token later, update this
value and sync the extension.

### Install and wire the extension

Helm install:

```bash
helm upgrade --install pde-argo-extension ./qubership-pde-operator/argocd_extension/charts/pde-argo-extension \
  -n argocd \
  -f values/pde-argo-extension.yaml
```

Argo CD install: sync the `pde-argo-extension` Application from the example above.

Then wire Argo CD using the three strategic-merge patches (or the `argoPatches.enabled` option on a merge-capable
custom Helm platform; do not enable it on upstream Helm against an existing Argo CD install). The exact patches and
their field details are in [argocd_extension/README.md](../../argocd_extension/README.md):

1. Enable proxy extensions in `argocd-cmd-params-cm` (`server.enable.proxy.extension: "true"`).
2. Register the extension service in `argocd-cm` (`extension.config.pde-argo-extension` pointing at
   `http://pde-argo-extension-backend.argocd.svc:8081`).
3. Add the PDE UI init container and volume mounts to the `argocd-server` Deployment.
4. Restart `argocd-server`:

```bash
kubectl -n argocd rollout restart deploy/argocd-server
```

### Argo CD RBAC and PDE write access

Append the PDE policy lines to `policy.csv` in `argocd-rbac-cm`, keeping existing Argo lines. With the default anchor
(`pde-operator` Application in project `default`):

```csv
p, role:pde-users, applications, get, default/pde-operator, allow
p, role:pde-users, extensions, invoke, pde-argo-extension, allow
g, admin, role:pde-users
g, pde-team, role:pde-users
```

- Replace `default/pde-operator` with `<project>/<application-name>` for a different anchor, and `pde-argo-extension`
  if you changed `extension.name`.
- `g, admin, role:pde-users` binds Argo CD's local admin; add `g, <sso-group-or-user>, role:pde-users` lines for other
  users or SSO groups.
- These policies only gate extension access and anchor read. PDE writes use the operator's shared allowlist
  (`auth.rbac.writeUsers` / `auth.rbac.writeGroups` in the operator values from section 1, comma-separated; the same
  list controls standalone OIDC writers when section 4 is used); Argo CD's local `admin` is always allowed to write in
  the extension.

Apply the updated allowlist values, restart the operator and the extension backend (the backend caches writer checks
for its TTL; a restart applies changes immediately):

```bash
kubectl -n pde-system rollout restart deploy/pde-operator
kubectl -n argocd rollout restart deploy/pde-argo-extension-backend
```

Verify the plugin:

1. Open Argo CD, sign in, and select **Pipelines** in the sidebar.
2. `/capabilities` behind the extension returns your write state; Argo CD's own header shows the signed-in user.
3. A reader can view catalog, runs, logs, and artifacts; a writer gets mutation controls and APIs. Non-writers receive
   `403 write_forbidden`.

## 8. Verification checklist

- `kubectl -n pde-system get pods` shows the operator Ready; `GET /health` and `GET /ready` return `200`.
- Standalone UI (`ui.enabled: true`): `https://pde.example.com/ui/` opens the login view; local admin and/or IdP login
  works; `/api/v1/auth/me` returns the expected username, provider, and `canWrite`.
- An admin Bearer call works, for example `curl -H "Authorization: Bearer $PDE_ADMIN_TOKEN" https://pde.example.com/api/v1/runs`
  or `/api/v1/profiles`; `/docs` is reachable in the browser with the admin token when needed.
- Catalog contains the imported templates/profiles; `POST /api/v1/runs` or the UI **Create** flow starts a Run Job;
  logs and artifacts are available.
- `/metrics` exposes `pde_operator_runs_queued`, `pde_operator_runs_in_progress`, and `pde_operator_runs_total`;
  MCP is available at `/api/v1/mcp/` with the admin Bearer token.
- Argo CD sidebar shows **Pipelines**; the UI opens for users with `role:pde-users`, and writes follow the operator
  `auth.rbac` allowlist (plus Argo CD's local `admin`).

If login, redirect, or permission checks fail, see the troubleshooting table in
[authentication.md](../authentication.md#troubleshooting); for Argo CD patch and extension details see
[argocd_extension/README.md](../../argocd_extension/README.md).

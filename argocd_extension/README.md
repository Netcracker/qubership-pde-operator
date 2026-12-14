# PDE Operator Argo CD Extension

System-level Argo CD UI (**Pipelines** system sidebar tab) plus a small Go backend, authenticated via **Argo CD proxy extensions**.

## Installation

### 0. Prerequisites - Anchor Application and Argo RBAC

Argo CD proxy extensions are scoped to an Argo CD Application. Every request from the PDE extension UI to
`argocd-server` carries an **anchor Application** in the `Argocd-Application-Name` and `Argocd-Project-Name`
headers, and Argo CD checks two permissions before proxying the request:

- `extensions, invoke, <extension-name>` - allows opening the PDE extension.
- `applications, get, <project>/<application>` - allows reading the anchor Application.

The extension backend does not use the anchor Application for PDE operations; it only gives Argo CD a concrete
project/application context to authorize against. Use any existing Application your users can read - typically the
Argo CD Application that deploys `pde-operator` (default anchor: Application namespace `argocd`, name `pde-operator`,
project `default`).

**Where to configure the anchor:**

- Extension chart values `ui.config.application` (`Argocd-Application-Name` header, format
  `<application-namespace>:<application-name>`, default `argocd:pde-operator`) and `ui.config.project`
  (`Argocd-Project-Name` header, default `default`). The application namespace is where Argo CD Application objects
  live (normally `argocd`), not the Argo CD project name.
- The chart writes them to ConfigMap `pde-argo-extension-ui-config` (`PDE_ANCHOR_APPLICATION`,
  `PDE_ANCHOR_PROJECT`); an `argocd-server` init container turns them into the UI runtime config
  (`window.__PDE_EXT__`). After changing the ConfigMap, restart `argocd-server`.
- Keep the `applications, get` RBAC line below in sync with this project/application pair. With the defaults and a
  `pde-operator` Application in project `default`, no chart change is needed.

**`argocd-rbac-cm` `policy.csv`:**

Append the PDE lines to the **`policy.csv`** key in `argocd-rbac-cm` (under `data:`) and keep existing Argo default
lines:

```csv
p, role:pde-users, applications, get, default/pde-operator, allow
p, role:pde-users, extensions, invoke, pde-argo-extension, allow
g, admin, role:pde-users
```

What each line controls:

- `p, role:pde-users, applications, get, default/pde-operator, allow` - lets the role read the anchor Application.
  The object is `<project>/<application-name>` and must match `ui.config.project` and the application name from
  `ui.config.application`. If your `policy.default` already grants `applications, get` broadly (for example,
  `role:readonly`), this requirement is already met; the explicit line keeps `role:pde-users` self-contained.
- `p, role:pde-users, extensions, invoke, pde-argo-extension, allow` - lets the role open the extension. The object is
  the extension name only; update it if you change `extension.name`.
- `g, admin, role:pde-users` - binds a subject to the role. `admin` is Argo CD's local admin; add your own lines such
  as `g, <sso-group-or-user>, role:pde-users` for other users or SSO groups.

You can define additional roles (for example per team) as long as each role carries both the `applications, get` and
`extensions, invoke` lines. These policies only gate extension access and anchor Application read; they do not grant
PDE write access (see below).

`argocd-rbac-cm` sample:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-rbac-cm
  namespace: argocd
data:
  policy.default: role:readonly
  policy.csv: |
    p, role:pde-users, applications, get, default/pde-operator, allow
    p, role:pde-users, extensions, invoke, pde-argo-extension, allow
    g, admin, role:pde-users
```

```bash
kubectl -n argocd edit configmap argocd-rbac-cm
```

**Read vs write:** Argo only gates who may open the extension (`invoke`) and read the anchor Application.
Mutations (start/retry/cancel runs, template/profile changes, cleanup, config import) are enforced by the
extension backend using `Argocd-Username` / `Argocd-User-Groups` against the operator writer allowlist
(`auth.rbac.writeUsers` / `auth.rbac.writeGroups` in the pde-operator chart); Argo CD's local `admin` user is always
allowed. The shared allowlist, Keycloak/group setup, and the backend cache (`backend.rbacCacheTtlSeconds`, default
300 seconds; restart the backend to apply changes immediately) are described in
[docs/authentication.md](../docs/authentication.md).

Anyone with `role:pde-users` can view catalog/runs/logs/artifacts. Only writers (users/groups on the allowlist, or
Argo CD's local `admin`) get mutate APIs and write UI controls.

### 1. Backend + UI ConfigMap

```bash
helm upgrade --install pde-argo-extension ./argocd_extension/charts/pde-argo-extension -n argocd \
  --set backend.operatorBaseUrl=http://pde-operator.pde-system.svc:8000 \
  --set backend.operatorApiToken=<admin-token>
```

Via Argo CD Apps, set `backend.operatorApiToken` explicitly (`lookup` does not run under `helm template`).

### 2. Wire Argo CD (manual patches)

Apply the three strategic-merge patches below (defaults match chart values). Adjust Service DNS, UI image, or ConfigMap name if you changed Helm names.

### 2a. Enable proxy extensions

```bash
kubectl -n argocd patch configmap argocd-cmd-params-cm --type merge -p '{"data":{"server.enable.proxy.extension":"true"}}'
```

### 2b. Register the proxy -> backend

```bash
kubectl -n argocd patch configmap argocd-cm --type merge --patch "$(cat <<'EOF'
data:
  extension.config.pde-argo-extension: |
    connectionTimeout: 2s
    keepAlive: 15s
    idleConnectionTimeout: 60s
    maxIdleConnections: 30
    services:
      - url: http://pde-argo-extension-backend.argocd.svc:8081
EOF
)"
```

### 2c. UI init container on `argocd-server`

```bash
kubectl -n argocd patch deployment argocd-server --type strategic --patch "$(cat <<'EOF'
spec:
  template:
    spec:
      volumes:
        - name: pde-argo-extension-ui
          emptyDir: {}
      initContainers:
        - name: pde-argo-extension-ui
          image: ghcr.io/netcracker/pde-argo-extension-ui:<tag>
          imagePullPolicy: IfNotPresent
          envFrom:
            - configMapRef:
                name: pde-argo-extension-ui-config
          volumeMounts:
            - name: pde-argo-extension-ui
              mountPath: /tmp/extensions
      containers:
        - name: argocd-server
          volumeMounts:
            - name: pde-argo-extension-ui
              mountPath: /tmp/extensions
EOF
)"
```

### 3. Restart `argocd-server`

```bash
kubectl -n argocd rollout restart deploy/argocd-server
```

## Optional: `argoPatches.enabled` (non-upstream Helm only)

Chart templates can emit the same three partial resources when:

```yaml
argoPatches:
  enabled: true
```

**Do not enable on upstream Helm** against an existing Argo install - Helm will refuse (or fight) objects it does not own (`argocd-cm`, `argocd-cmd-params-cm`, `argocd-server`).
This flag is for custom Helm platforms that support patch output into already-installed apps (values-driven).

## Images

Prebuilt images are published to GHCR:

| Component         | Image                                           |
|-------------------|-------------------------------------------------|
| Operator          | `ghcr.io/netcracker/pde-operator`               |
| Extension backend | `ghcr.io/netcracker/pde-argo-extension-backend` |
| Extension UI      | `ghcr.io/netcracker/pde-argo-extension-ui`      |

Build locally from the repository root:

```bash
docker build -f pde_operator/Dockerfile -t pde-operator:<tag> .
docker build -f argocd_extension/backend/Dockerfile -t pde-argo-extension-backend:<tag> argocd_extension/backend
docker build -f argocd_extension/ui/Dockerfile -t pde-argo-extension-ui:<tag> argocd_extension/ui
```

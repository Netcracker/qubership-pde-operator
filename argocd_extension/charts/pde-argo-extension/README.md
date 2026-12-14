# PDE Argo CD extension chart

Deploys the **backend** (proxy to PDE Operator) and the **UI ConfigMap**.
Wire Argo CD with the kubectl patches in [argocd_extension/README.md](../../README.md)
(or enable `argoPatches` on merge-capable custom Helm platforms).

```bash
helm upgrade --install pde-argo-extension ./argocd_extension/charts/pde-argo-extension -n argocd \
  --set backend.operatorBaseUrl=http://pde-operator.pde-system.svc:8000 \
  --set backend.operatorApiToken=<admin-token>
```

When installing via Argo CD, set `backend.operatorApiToken` explicitly - Helm `lookup` of the operator Secret does not run during `helm template`.

| Key                                           | Default                                   | Purpose                                                                       |
|-----------------------------------------------|-------------------------------------------|-------------------------------------------------------------------------------|
| `extension.name`                              | `pde-argo-extension`                      | Proxy path + ConfigMap `PDE_EXTENSION_NAME`                                   |
| `extension.port`                              | `8081`                                    | Backend listen port                                                           |
| `ui.config.application`                       | `argocd:pde-operator`                     | Anchor `Argocd-Application-Name` (`<namespace>:<name>`); see extension readme |
| `ui.config.project`                           | `default`                                 | Anchor `Argocd-Project-Name`                                                  |
| `backend.operatorBaseUrl`                     | `http://pde-operator.pde-system.svc:8000` | Any reachable operator URL                                                    |
| `backend.operatorApiToken` / `operatorSecret` | token or lookup                           | Admin token (lookup only on live `helm install`)                              |
| `backend.rbacCacheTtlSeconds`                 | `300`                                     | Writer-check cache TTL in seconds; restart backend to apply changes now       |
| `ui.image.*`                                  | `pde-argo-extension-ui`                   | UI init image (manual patch / argoPatches)                                    |
| `argoPatches.enabled`                         | `false`                                   | Emit Argo merge patches (custom Helm only)                                    |

**Do not** set `argoPatches.enabled=true` on upstream Helm against an existing Argo install. Use the manual patches in the extension readme instead.

**Reconfigure UI:** edit ConfigMap `pde-argo-extension-ui-config`, then restart `argocd-server`. The anchor
Application values (`ui.config.application` / `ui.config.project`) must match the `applications, get` line in
`argocd-rbac-cm`; see [argocd_extension/README.md](../../README.md).

**Writers** come from the pde-operator chart's `auth.rbac.writeUsers` / `auth.rbac.writeGroups`: the backend asks the
operator with `Argocd-Username` / `Argocd-User-Groups` and caches each answer for `backend.rbacCacheTtlSeconds`
(default 300 seconds). Argo CD's local `admin` user is always allowed to write. Restart the backend deployment to apply
an allowlist change immediately instead of waiting for the cache to expire. See
[docs/authentication.md](../../../docs/authentication.md) for the shared allowlist and Keycloak setup.

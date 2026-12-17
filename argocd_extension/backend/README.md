# PDE extension backend

Gateway in front of pde-operator, reached via Argo CD proxy extensions.

- Listens on `:8081` (`pde-argo-extension-backend` Service)
- Forwards paths to `pde-operator/api/v1/*`
- Injects `Authorization: Bearer <auth token>`; strips inbound `Cookie` / `Authorization`
- Enforces write access using `Argocd-Username` / `Argocd-User-Groups` against the operator writer allowlist
  (`POST /api/v1/auth/can-write`, cached for `PDE_RBAC_CACHE_TTL_SECONDS`; Argo CD's local `admin` user is always
  allowed)
- Serves `GET /capabilities` -> `{ "canWrite": bool, "username": string }`

Argo strips `/extensions/<name>` before forwarding (`/runs`, `/profiles`, ...).

| Variable                      | Default                                   | Purpose                              |
|-------------------------------|-------------------------------------------|--------------------------------------|
| `LISTEN_ADDR`                 | `:8081`                                   | Listen address                       |
| `PDE_OPERATOR_BASE_URL`       | `http://pde-operator.pde-system.svc:8000` | Operator base                        |
| `PDE_OPERATOR_API_TOKEN`      | _(required)_                              | Auth token                           |
| `PDE_RBAC_CACHE_TTL_SECONDS`  | `300`                                     | Writer-check cache TTL in seconds    |

`PDE_RBAC_CACHE_TTL_SECONDS` accepts a positive integer number of seconds; any other value logs a warning and uses
300. Restart the backend to apply an allowlist change immediately instead of waiting for the cache to expire.

Non-writers may only use `GET`/`HEAD`/`OPTIONS`. Other methods return `403` with `write_forbidden`. If the operator
cannot be reached for a writer check, the backend denies the write.

```bash
docker build -t pde-argo-extension-backend:<tag> .
```

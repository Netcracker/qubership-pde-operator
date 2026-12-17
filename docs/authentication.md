# Authentication and access control

PDE Operator accepts three kinds of caller credentials:

| Credential                                                    | Used by                   | Scope                                                                                |
|---------------------------------------------------------------|---------------------------|--------------------------------------------------------------------------------------|
| Admin Bearer (`PDE_OPERATOR_API_ADMIN_TOKEN`)                 | CI, scripts, `/docs`, MCP | Full API                                                                             |
| Job JWT (minted per run, signed with `job_token_signing_key`) | PDE Job pods              | That run's deliveries and artifacts, parent `state` on retry, `GET /runs/{id}/input` |
| Session cookie (`pde_session`)                                | Standalone UI             | `GET`/`HEAD`/`OPTIONS` on every API route; mutations only with write access          |

An `Authorization` header always selects the Bearer path and never falls back to the session cookie. `/health` and
`/ready` stay open, as do the login and OAuth callback routes below.

## Standalone UI login

The standalone UI at `/ui` shows a login view with a local admin form and a **Sign in with IdP** button. Both forms
are always shown; each path works when enabled (local admin is enabled by default, OIDC is disabled by default).

### Local admin

- Local admin login is controlled by `auth_local_admin_enabled` (default `true`; chart `auth.local.enabled`). When
  it is `false`, the login view still shows the local form, but every local login answers `401 invalid_credentials`
  and existing local sessions are rejected. Disable it for IdP-only deployments.
- When enabled, there is exactly one local account: `auth_local_admin_username` (default `admin`) and the plaintext
  password in `auth_local_admin_password`. The operator hashes the password with argon2id at startup.
- When local admin is enabled and `auth_local_admin_password` is empty at startup, the operator generates a random
  password and logs it once at `WARNING`. The Helm chart generates `auth.local.adminPassword` on first install when
  local admin is enabled and the value is empty, and reuses it from the release Secret on upgrade.
- Changing `auth_local_admin_password` invalidates existing local sessions. Changing `session_signing_key` invalidates
  every session. Sessions also expire after `session_ttl_seconds` (default 28800, 8 hours).
- The local login has no rate limiting, lockout, or MFA. Keep it behind TLS and ingress throttling if it is exposed.
- Wrong username and wrong password return the same `401 invalid_credentials` body.
- Unless disabled, the local admin stays available while OIDC is enabled and doubles as a break-glass account.

To read the generated chart password:

```bash
kubectl -n pde-system get secret pde-operator \
  -o jsonpath='{.data.local-admin-password}' | base64 -d; echo
```

### OpenID Connect (OIDC)

Enable SSO with `auth_oidc_enabled=true` and set `oidc_issuer`, `oidc_client_id`, and `oidc_client_secret`.
`oidc_scopes` defaults to `openid profile email` and must include `openid`. The operator requires all three provider
settings at startup when OIDC is enabled.

The flow is Authorization Code with PKCE (`S256`) and a nonce. The operator validates the response `state`, the ID
token signature (through provider JWKS), `iss`, `aud`/`azp`, `exp`/`iat`, and the `nonce`.

- `oidc_username_claim` (default `preferred_username`) becomes the session username.
- `oidc_groups_claim` (default `groups`) supplies group membership. A single string is treated as one group; a list of
  strings is accepted as-is. If the username is missing or the groups claim is absent from the ID token, the operator
  reads the missing claims from the provider's `userinfo_endpoint`.
- `public_url` is the browser-facing base URL of the operator (for example `https://pde.example.com`). When set, the
  OIDC redirect URI and the CSRF origin baseline use it; when empty they are derived from the request. Set it behind a
  reverse proxy or ingress so redirects and origin checks use the external URL and scheme.

### Chart values example

```yaml
operator:
  publicUrl: "https://pde.example.com"

auth:
  oidc:
    enabled: true
    issuer: "https://keycloak.example.com/realms/pde"
    clientId: "pde-operator"
    clientSecret: "<client-secret>"
    scopes: "openid profile email"
    usernameClaim: preferred_username
    groupsClaim: groups
```

The same settings are available as `PDE_OPERATOR_*` environment variables; see the
[operator README](../pde_operator/README.md) for the full env table and the
[operator chart README](../pde_operator/charts/pde-operator/README.md) for chart values.

### Session cookie and CSRF

- The session is a signed, self-contained JWT (`HS256` over `session_signing_key`) stored in the `pde_session` cookie
  with `HttpOnly`, `Path=/`, `SameSite=Lax`, and `Secure` when `session_cookie_secure=true`.
- `session_cookie_secure` defaults to `false` so plain HTTP installs work. Enable it when the UI is served over HTTPS;
  with `true` over HTTP the browser will not send the cookie and login appears to loop.
- An OIDC session's `can_write` value is decided at login from the writer allowlist and stays fixed for the session.
  Re-login after changing the allowlist to pick up the new value.
- On an unsafe method (`POST`, `PUT`, `PATCH`, `DELETE`), a session-authenticated request must have `can_write=true` and
  pass the same-origin check: `Origin` must match the operator's canonical origin, and `Sec-Fetch-Site`, when present,
  must be `same-origin`. Failures answer `403 write_forbidden` or `403 cross_origin_forbidden`.
- `POST /api/v1/auth/logout` clears the `pde_session` cookie when the request passes the same-origin check. It
  does not end the provider's SSO session: clicking **Sign in with IdP** again may log the same user in without a
  prompt.

## Writer allowlist

The writer allowlist is shared by standalone OIDC sessions and the Argo CD extension backend:

- `rbac_write_users` and `rbac_write_groups` are comma-separated strings (chart values `auth.rbac.writeUsers` and
  `auth.rbac.writeGroups`, both `""` by default).
- A caller is a writer when its username is in `writeUsers` or one of its groups is in `writeGroups`. Matching is
  exact and case-sensitive.
- Standalone OIDC sessions match the `username_claim` and `groups_claim` values from the provider.
- The Argo CD extension backend matches `Argocd-Username` and `Argocd-User-Groups` by calling
  `POST /api/v1/auth/can-write` on the operator with the admin Bearer token. It caches each answer for
  `backend.rbacCacheTtlSeconds` / `PDE_RBAC_CACHE_TTL_SECONDS` (default 300 seconds).
  Operator failures are not cached and deny the write.
- Argo CD's local `admin` user is always allowed to write in the extension and never needs to be added to the
  allowlist.
- Restart the extension backend deployment to apply an allowlist change immediately instead of waiting for the cache
  TTL. The operator itself reads its settings at startup, so restart it after changing `rbac_write_users` /
  `rbac_write_groups`.

## Configuring Keycloak

The steps work with a modern Keycloak admin console (22+); older versions have the same items under slightly different
menus. The realm and issuer URL are the realm's base path, for example
`https://keycloak.example.com/realms/pde`.

### 1. Create the client

Clients -> Create client:

- Client ID: `pde-operator` (or any value you also put in `oidc_client_id`)
- Client authentication: **On** (confidential client; the operator sends a client secret)
- Standard flow: **On**; Direct access grants and implicit can stay off
- Valid redirect URIs: `<public-url>/api/v1/auth/callback`, for example
  `https://pde.example.com/api/v1/auth/callback`
- Web origins: not required (the flow uses browser redirects, not CORS)
- Advanced -> Proof Key for Code Exchange Code Challenge Method: `S256` (the operator always sends an S256
  challenge; setting it enforces PKCE on the client too)

Copy the secret from the client's Credentials tab into `oidc_client_secret` / `auth.oidc.clientSecret`.

The redirect URI is built from `public_url` when set, otherwise from the request origin, followed by
`<api_prefix>/auth/callback` (default `/api/v1/auth/callback`). It must match a Keycloak Valid redirect URI exactly,
including scheme and port.

### 2. Add the `groups` claim

The operator reads `groups` from the ID token, falling back to the UserInfo endpoint when the claim is absent from the
ID token.

- Clients -> `pde-operator` -> Client scopes -> Add client scope -> choose the built-in `groups` scope -> Add.
- If the realm has no built-in `groups` scope, create a client scope with a **Group Membership** mapper: Token Claim
  Name `groups`, **Full group path: Off**, Add to ID token On, Add to userinfo On. Attach the scope to the client.

Full group path must be off so group values arrive as `pde-writers` instead of `/pde-writers` and match
`writeGroups`. If your provider uses another claim name, set `oidc_groups_claim` / `auth.oidc.groupsClaim` instead.

### 3. Create groups and users

- Groups -> Create group, for example `pde-writers`.
- Users -> Add user (for example `alice`), set a password on the Credentials tab.
- Open the user -> Groups -> Join `pde-writers` for writers; add a viewer user with no writer group.
- `preferred_username` is included in the ID token when the `profile` scope is requested (it is by default).

### 4. Verify

1. Check discovery returns the issuer you configured:
   `curl -s <issuer>/.well-known/openid-configuration` should show the same `issuer` value (no trailing slash).
2. Open `/ui/`, click **Sign in with IdP**, and log in as a writer or viewer.
3. `GET /api/v1/auth/me` returns `{"username": "...", "canWrite": ..., "provider": "oidc"}`.
4. A writer can mutate runs (`POST /api/v1/runs`); a viewer gets `403 write_forbidden`.

## Argo CD extension authentication

In Argo CD plugin mode, Argo CD itself authenticates users (its own SSO or local account) and must grant access to the
extension through `argocd-rbac-cm`: `applications, get` on the anchor Application and `extensions, invoke` on the
extension. The anchor Application is any Argo CD Application the user can read, typically the Application that deploys
`pde-operator`; the extension UI sends its namespace/name and project in the `Argocd-Application-Name` /
`Argocd-Project-Name` headers. Anchor configuration and `argocd-rbac-cm` policy customization are covered in
[argocd_extension/README.md](../argocd_extension/README.md). The Argo CD proxy forwards the authenticated identity as
`Argocd-Username` and `Argocd-User-Groups` to the extension backend.

The extension backend proxies requests to the operator with the admin Bearer token and enforces PDE write access itself:
Argo CD's local `admin` user is always a writer, and every other user/group is checked against the shared writer
allowlist described above. Users with read access can view catalog, runs, logs, and artifacts; only writers get mutate
APIs and write controls. Installation and Argo patches are covered in
[argocd_extension/README.md](../argocd_extension/README.md).

## Auth API routes

| Route                         | Authentication                                 | Purpose                                                                                                       |
|-------------------------------|------------------------------------------------|---------------------------------------------------------------------------------------------------------------|
| `GET /api/v1/auth/me`         | Session cookie                                 | Current identity (`username`, `canWrite`, `provider`); `401 not_authenticated` without a session              |
| `POST /api/v1/auth/login`     | Public                                         | Local admin login (`{username, password, returnTo?}`); sets the cookie or answers `401 invalid_credentials`   |
| `POST /api/v1/auth/logout`    | Same-origin request                            | Clears the cookie (`204`); always requires the same-origin check                                              |
| `GET /api/v1/auth/login/oidc` | Public                                         | Starts the OIDC flow; redirects to `/ui/login?error=oidc_not_configured` when OIDC is disabled                |
| `GET /api/v1/auth/callback`   | Signed flow cookie                             | Completes the OIDC flow and sets the session cookie; failures redirect to `/ui/login?error=oidc_login_failed` |
| `POST /api/v1/auth/can-write` | Admin Bearer (or a same-origin writer session) | Checks `{username, groups}` against the writer allowlist and returns `{canWrite}`                             |

## Troubleshooting

| Symptom                                                                     | Cause and fix                                                                                                                                                                                                                                                                                                                                                          |
|-----------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Keycloak says **Invalid parameter: redirect_uri**                           | The `redirect_uri` in the address bar does not match the client's Valid redirect URIs. Decode it, then add that exact value to the client; check scheme (`http` vs `https`), host, port, and `/api/v1/auth/callback`. Set `operator.publicUrl` to the browser-facing URL behind a proxy or ingress. Adding `<public-url>/api/v1/auth/*` temporarily helps spot a typo. |
| Login view shows **SSO login is not configured for this deployment**        | `auth_oidc_enabled` is false. Enable OIDC and set issuer, client ID, and client secret.                                                                                                                                                                                                                                                                                |
| Login view shows **SSO login failed**                                       | The provider flow failed: wrong client secret, issuer mismatch, missing `openid` scope, client not confidential, missing username claim, or an invalid/expired ID token. Check the provider events and the operator log.                                                                                                                                               |
| Login succeeds, then the login view appears again                           | `session_cookie_secure` is true over plain HTTP, or the cookie is blocked. Use HTTPS or set `session_cookie_secure=false` for HTTP.                                                                                                                                                                                                                                    |
| `401 not_authenticated`                                                     | No session cookie, expired session, or invalidated by a password or signing-key change. Sign in again.                                                                                                                                                                                                                                                                 |
| `401 invalid_credentials`                                                   | Wrong local admin username or password, or local admin is disabled (`auth_local_admin_enabled=false`, chart `auth.local.enabled=false`) while the form is still shown. Read the generated password from the release Secret if it was not supplied.                                                                                                                     |
| `403 write_forbidden`                                                       | The user is not on the writer allowlist, or an OIDC session predates the allowlist change. Add the username/group, restart the operator if its settings changed, and sign in again for OIDC. For the Argo extension, restart the backend or wait for the cache TTL.                                                                                                    |
| `403 cross_origin_forbidden`                                                | The browser origin does not match the operator's canonical origin. Set `operator.publicUrl` to the exact browser-facing URL (scheme, host, port).                                                                                                                                                                                                                      |
| Allowlist change does not take effect                                       | The operator reads `rbac_write_*` at startup; restart it. OIDC sessions snapshot `can_write` at login; sign out and back in. The extension backend caches answers for up to `backend.rbacCacheTtlSeconds`; restart it to apply immediately.                                                                                                                            |
| Logout does not ask for another user on **Sign in with IdP**                | The provider SSO session is still active; the operator logout clears only `pde_session`. Sign out in the provider or use a private window.                                                                                                                                                                                                                             |
| Sessions drop after every restart, or replicas reject each other's sessions | `session_signing_key` or `auth_local_admin_password` is unset and generated at startup. Set stable values in the chart or environment.                                                                                                                                                                                                                                 |

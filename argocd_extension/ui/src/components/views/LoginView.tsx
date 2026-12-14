import { apiJson } from "../../api/client";
import { getHost } from "../../host/registry";
import { Btn, Field, StatusMessage } from "../ui";

type LoginBody = { returnTo?: string };

const OIDC_ERROR_MESSAGES: Record<string, string> = {
  oidc_not_configured: "SSO login is not configured for this deployment.",
  oidc_login_failed: "SSO login failed. Try again or use the local login.",
};

export function LoginView() {
  const host = getHost();
  const [username, setUsername] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [submitting, setSubmitting] = React.useState(false);
  const [error, setError] = React.useState("");

  React.useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("error");
    if (!code) return;
    setError(OIDC_ERROR_MESSAGES[code] ?? "Sign-in failed. Try again or use the local login.");
    params.delete("error");
    const query = params.toString();
    const search = query ? `?${query}` : "";
    window.history.replaceState(null, "", `${window.location.pathname}${search}${window.location.hash}`);
  }, []);

  const submit = React.useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault();
      setSubmitting(true);
      setError("");
      try {
        const body = (await apiJson("/auth/login", {
          method: "POST",
          body: JSON.stringify({ username, password, returnTo: window.location.pathname }),
        })) as LoginBody;
        window.location.assign(body?.returnTo || `${host.routePrefix}/`);
      } catch (e: any) {
        if (e?.status === 401) setError("Invalid username or password.");
        else if (typeof e?.status === "number") setError(`Sign-in failed (HTTP ${e.status}).`);
        else setError("Cannot reach the PDE Operator API.");
      } finally {
        setSubmitting(false);
      }
    },
    [host, username, password],
  );

  return (
    <div className="pde-ext">
      <div className="pde-shell">
        <section className="pde-login">
          <h2 className="pde-login-title">Sign in to PDE Operator</h2>
          <StatusMessage kind="error" text={error} onDismiss={() => setError("")} />
          <form className="pde-login-form" onSubmit={submit}>
            <Field label="Username">
              <input
                className="pde-input"
                value={username}
                autoComplete="username"
                onChange={(e: React.ChangeEvent<HTMLInputElement>) => setUsername(e.target.value)}
              />
            </Field>
            <Field label="Password">
              <input
                className="pde-input"
                type="password"
                value={password}
                autoComplete="current-password"
                onChange={(e: React.ChangeEvent<HTMLInputElement>) => setPassword(e.target.value)}
              />
            </Field>
            <div className="pde-login-actions">
              <Btn primary type="submit" disabled={submitting || !username}>
                {submitting ? "Signing in..." : "Sign in"}
              </Btn>
              <Btn
                href={`${host.apiBase}/auth/login/oidc?returnTo=${encodeURIComponent(window.location.pathname)}`}
              >
                Sign in with IdP
              </Btn>
            </div>
          </form>
        </section>
      </div>
    </div>
  );
}

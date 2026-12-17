import { apiJson } from "../../api/client";
import { getHost } from "../../host/registry";
import { UNAUTHORIZED_EVENT } from "../../lib/authEvents";

const AUTH_PROBE_TIMEOUT_MS = 15000;

export type AuthStatus = "loading" | "unauthenticated" | "authenticated" | "error";

export type AuthState = {
  status: AuthStatus;
  username: string;
  canWrite: boolean;
  retry: () => void;
};

type Identity = Omit<AuthState, "retry">;

const LOADING: Identity = { status: "loading", username: "", canWrite: false };
const UNAUTHENTICATED: Identity = { status: "unauthenticated", username: "", canWrite: false };
const UNREACHABLE: Identity = { status: "error", username: "", canWrite: false };

/** Resolves the current identity from the operator session or the Argo CD extension backend. */
export function useAuth(): AuthState {
  const host = getHost();
  const standalone = host.kind === "standalone";
  const [identity, setIdentity] = React.useState<Identity>(LOADING);
  const [attempt, setAttempt] = React.useState(0);

  React.useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), AUTH_PROBE_TIMEOUT_MS);
    setIdentity(LOADING);
    void apiJson(standalone ? "/auth/me" : "/capabilities", { signal: controller.signal })
      .then((body: any) => {
        if (cancelled) return;
        setIdentity({
          status: "authenticated",
          username: typeof body?.username === "string" ? body.username : "",
          canWrite: !!body?.canWrite,
        });
      })
      .catch((e: any) => {
        if (cancelled) return;
        setIdentity(standalone && e?.status === 401 ? UNAUTHENTICATED : UNREACHABLE);
      })
      .finally(() => window.clearTimeout(timer));
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [standalone, attempt]);

  React.useEffect(() => {
    if (!standalone) return;
    const onUnauthorized = () => setIdentity(UNAUTHENTICATED);
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [standalone]);

  const retry = React.useCallback(() => setAttempt((n) => n + 1), []);
  return { ...identity, retry };
}

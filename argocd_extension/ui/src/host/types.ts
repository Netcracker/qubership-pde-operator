export type HostKind = "standalone" | "argo";

export type HostConfig = {
  kind: HostKind;
  apiBase: string;
  routePrefix: string;
  credentials: RequestCredentials;
  authHeaders(): Record<string, string>;
};

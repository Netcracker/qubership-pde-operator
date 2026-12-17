import type { HostConfig } from "./types";

export const standaloneHost: HostConfig = {
  kind: "standalone",
  apiBase: "/api/v1",
  routePrefix: "/ui",
  credentials: "same-origin",
  authHeaders() {
    return {};
  },
};

import { getHost } from "../host/registry";
import { UNAUTHORIZED_EVENT } from "../lib/authEvents";

function apiUrl(path: string) {
  const { apiBase } = getHost();
  return `${apiBase}${path.startsWith("/") ? path : `/${path}`}`;
}

function notifyUnauthorized(path: string, status: number) {
  if (status !== 401) return;
  const host = getHost();
  if (host.kind !== "standalone" || path.startsWith("/auth/")) return;
  window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
}

function requestHeaders(extra?: HeadersInit): Record<string, string> {
  const host = getHost();
  return {
    "Content-Type": "application/json",
    ...host.authHeaders(),
    ...(extra as Record<string, string> | undefined),
  };
}

async function parseApiResponse(path: string, response: Response) {
  const text = await response.text();
  const body = text ? (() => { try { return JSON.parse(text); } catch { return text; } })() : null;
  if (!response.ok) {
    notifyUnauthorized(path, response.status);
    const detail =
      body && typeof body === "object" && "detail" in body
        ? (body as any).detail
        : typeof body === "string" && body.trim()
          ? body.trim()
          : response.statusText;
    const err: any = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = response.status;
    throw err;
  }
  return body;
}

export async function apiJson(path: string, init?: RequestInit) {
  const host = getHost();
  const response = await fetch(apiUrl(path), {
    ...init,
    headers: { ...requestHeaders(), ...(init?.headers as Record<string, string> | undefined) },
    credentials: host.credentials,
  });
  return parseApiResponse(path, response);
}

export async function apiForm(path: string, form: FormData) {
  const host = getHost();
  const response = await fetch(apiUrl(path), {
    method: "POST",
    headers: host.authHeaders(),
    credentials: host.credentials,
    body: form,
  });
  return parseApiResponse(path, response);
}

export async function apiText(path: string) {
  const host = getHost();
  const response = await fetch(apiUrl(path), {
    headers: host.authHeaders(),
    credentials: host.credentials,
  });
  if (!response.ok) {
    notifyUnauthorized(path, response.status);
    if (response.status === 404) {
      const err: any = new Error("not_found");
      err.status = 404;
      throw err;
    }
    const err: any = new Error(`HTTP ${response.status}`);
    err.status = response.status;
    throw err;
  }
  return await response.text();
}

async function downloadFile(path: string, init: RequestInit | undefined, fallbackFilename: string) {
  const host = getHost();
  const response = await fetch(apiUrl(path), {
    ...init,
    headers: host.authHeaders(),
    credentials: host.credentials,
  });
  if (!response.ok) {
    notifyUnauthorized(path, response.status);
    const detail = await response.text();
    const err: any = new Error(detail || `Download failed (${response.status})`);
    err.status = response.status;
    throw err;
  }
  const blob = await response.blob();
  const disposition = response.headers.get("Content-Disposition") || "";
  const match = /filename="([^"]+)"/.exec(disposition);
  const filename = match ? match[1] : fallbackFilename;
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export async function downloadArtifact(runId: string, kind: string) {
  await downloadFile(`/runs/${runId}/artifacts/${kind}`, undefined, `${kind}.bin`);
}

export async function downloadConfig() {
  await downloadFile("/manage/config/export", { method: "POST" }, "pde-config.yaml");
}

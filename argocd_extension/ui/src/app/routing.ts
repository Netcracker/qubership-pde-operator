import { getHost } from "../host/registry";
import {
  DETAIL_SUBVIEWS,
  SETTINGS_SUBVIEWS,
  type CatalogSubview,
  type CreateMode,
  type DetailSubview,
  type ProfileSubview,
  type ScheduleSubview,
  type SettingsSubview,
  type Tab,
} from "../lib/types";

export type RouteState = {
  tab: Tab;
  createMode: CreateMode;
  runId: string;
  templateId: string;
  profileSubview: ProfileSubview;
  profileId: string;
  catalogSubview: CatalogSubview;
  catalogId: string;
  scheduleSubview: ScheduleSubview;
  scheduleId: string;
  detailSubview: DetailSubview;
  settingsSubview: SettingsSubview;
};

const DETAIL_SUBVIEW_SET = new Set<DetailSubview>(DETAIL_SUBVIEWS);
const SETTINGS_SUBVIEW_SET = new Set<SettingsSubview>(SETTINGS_SUBVIEWS);

function routePrefix(): string {
  return getHost().routePrefix;
}

export function appPathname(): string {
  const base = document.querySelector("head > base")?.getAttribute("href")?.replace(/\/$/, "") || "";
  let path = window.location.pathname;
  if (base && path.startsWith(base)) {
    path = path.slice(base.length) || "/";
  }
  return path.replace(/\/$/, "") || "/";
}

function emptyRoute(): RouteState {
  return {
    tab: "catalog",
    createMode: "create",
    runId: "",
    templateId: "",
    profileSubview: "list",
    profileId: "",
    catalogSubview: "list",
    catalogId: "",
    scheduleSubview: "list",
    scheduleId: "",
    detailSubview: "info",
    settingsSubview: "general",
  };
}

function appPathParts(pathname = appPathname()): string[] {
  const prefix = routePrefix();
  const rest = pathname === prefix || pathname.startsWith(prefix + "/") ? pathname.slice(prefix.length) : "";
  return rest.split("/").filter(Boolean);
}

export function parseRoute(pathname = appPathname()): RouteState {
  const parts = appPathParts(pathname);
  const empty = emptyRoute();

  if (parts[0] === "catalog") {
    if (parts[1] === "new") {
      return { ...empty, tab: "catalog", catalogSubview: "create" };
    }
    if (parts[1] && parts[2] === "edit") {
      return { ...empty, tab: "catalog", catalogSubview: "edit", catalogId: parts[1] };
    }
    return { ...empty, tab: "catalog", catalogSubview: "list" };
  }
  if (parts[0] === "runs" && parts[1] && parts[1] !== "template" && parts[1] !== "schedule") {
    const sub = parts[2];
    const detailSubview: DetailSubview = DETAIL_SUBVIEW_SET.has(sub as DetailSubview) ? (sub as DetailSubview) : "info";
    return { ...empty, tab: "detail", runId: parts[1], detailSubview };
  }
  if (parts[0] === "create" && parts[1] === "from" && parts[2]) {
    return { ...empty, tab: "create", createMode: "create", templateId: parts[2] };
  }
  if (parts[0] === "create") {
    return { ...empty, tab: "create", createMode: "create" };
  }
  if (parts[0] === "retry" && parts[1]) {
    return { ...empty, tab: "create", createMode: "retry", runId: parts[1] };
  }
  if (parts[0] === "profiles") {
    if (parts[1] === "new") {
      return { ...empty, tab: "profiles", profileSubview: "create" };
    }
    if (parts[1] && parts[2] === "edit") {
      return { ...empty, tab: "profiles", profileSubview: "edit", profileId: parts[1] };
    }
    return { ...empty, tab: "profiles", profileSubview: "list" };
  }
  if (parts[0] === "schedules") {
    if (parts[1] === "new") {
      if (parts[2] === "from" && parts[3]) {
        return { ...empty, tab: "schedules", scheduleSubview: "create", templateId: parts[3] };
      }
      return { ...empty, tab: "schedules", scheduleSubview: "create" };
    }
    if (parts[1] && parts[2] === "edit") {
      return { ...empty, tab: "schedules", scheduleSubview: "edit", scheduleId: parts[1] };
    }
    return { ...empty, tab: "schedules", scheduleSubview: "list" };
  }
  if (parts[0] === "settings") {
    const sub = parts[1];
    const settingsSubview: SettingsSubview = SETTINGS_SUBVIEW_SET.has(sub as SettingsSubview)
      ? (sub as SettingsSubview)
      : "general";
    return { ...empty, tab: "settings", settingsSubview };
  }
  if (parts[0] === "runs") {
    if (parts[1] === "template" && parts[2]) {
      return { ...empty, tab: "list", templateId: parts[2] };
    }
    if (parts[1] === "schedule" && parts[2]) {
      return { ...empty, tab: "list", scheduleId: parts[2] };
    }
    return { ...empty, tab: "list" };
  }
  return empty;
}

export function pathFor(state: Partial<RouteState> & Pick<RouteState, "tab">): string {
  const prefix = routePrefix();
  const createMode = state.createMode || "create";
  const runId = state.runId || "";
  const templateId = state.templateId || "";
  const profileSubview = state.profileSubview || "list";
  const profileId = state.profileId || "";
  const catalogSubview = state.catalogSubview || "list";
  const catalogId = state.catalogId || "";
  const scheduleSubview = state.scheduleSubview || "list";
  const scheduleId = state.scheduleId || "";
  const detailSubview = state.detailSubview || "info";
  const settingsSubview = state.settingsSubview || "general";

  switch (state.tab) {
    case "catalog":
      if (catalogSubview === "create") return `${prefix}/catalog/new`;
      if (catalogSubview === "edit" && catalogId) return `${prefix}/catalog/${catalogId}/edit`;
      return `${prefix}/catalog`;
    case "detail":
      return runId ? `${prefix}/runs/${runId}/${detailSubview}` : `${prefix}/runs`;
    case "create":
      if (createMode === "retry" && runId) return `${prefix}/retry/${runId}`;
      if (templateId) return `${prefix}/create/from/${templateId}`;
      return `${prefix}/create`;
    case "profiles":
      if (profileSubview === "create") return `${prefix}/profiles/new`;
      if (profileSubview === "edit" && profileId) return `${prefix}/profiles/${profileId}/edit`;
      return `${prefix}/profiles`;
    case "schedules":
      if (scheduleSubview === "create") {
        if (templateId) return `${prefix}/schedules/new/from/${templateId}`;
        return `${prefix}/schedules/new`;
      }
      if (scheduleSubview === "edit" && scheduleId) return `${prefix}/schedules/${scheduleId}/edit`;
      return `${prefix}/schedules`;
    case "settings":
      return `${prefix}/settings/${settingsSubview}`;
    case "list":
    default:
      if (state.templateId) return `${prefix}/runs/template/${state.templateId}`;
      if (scheduleId) return `${prefix}/runs/schedule/${scheduleId}`;
      return `${prefix}/runs`;
  }
}

function browserPath(appPath: string): string {
  const base = document.querySelector("head > base")?.getAttribute("href")?.replace(/\/$/, "") || "";
  return `${base}${appPath}` || appPath;
}

export type RouteTarget = Partial<RouteState> & Pick<RouteState, "tab">;

function urlFor(appPath: string): string {
  return browserPath(appPath) + window.location.search + window.location.hash;
}

export function navigate(appPath: string, { replace = false } = {}) {
  const url = urlFor(appPath);
  if (replace) window.history.replaceState(null, "", url);
  else window.history.pushState(null, "", url);
}

export function hrefFor(state: RouteTarget): string {
  return urlFor(pathFor(state));
}

export const routes = {
  catalogList: (): RouteTarget => ({ tab: "catalog", catalogSubview: "list" }),
  catalogCreate: (): RouteTarget => ({ tab: "catalog", catalogSubview: "create" }),
  catalogEdit: (catalogId: string): RouteTarget => ({ tab: "catalog", catalogSubview: "edit", catalogId }),
  create: (): RouteTarget => ({ tab: "create", createMode: "create" }),
  createFromTemplate: (templateId: string): RouteTarget => ({ tab: "create", createMode: "create", templateId }),
  retry: (runId: string): RouteTarget => ({ tab: "create", createMode: "retry", runId }),
  runs: (): RouteTarget => ({ tab: "list" }),
  templateHistory: (templateId: string): RouteTarget => ({ tab: "list", templateId }),
  scheduleHistory: (scheduleId: string): RouteTarget => ({ tab: "list", scheduleId }),
  runDetail: (runId: string, detailSubview: DetailSubview = "info"): RouteTarget => ({
    tab: "detail",
    runId,
    detailSubview,
  }),
  profiles: (): RouteTarget => ({ tab: "profiles", profileSubview: "list" }),
  profileCreate: (): RouteTarget => ({ tab: "profiles", profileSubview: "create" }),
  profileEdit: (profileId: string): RouteTarget => ({ tab: "profiles", profileSubview: "edit", profileId }),
  schedules: (): RouteTarget => ({ tab: "schedules", scheduleSubview: "list" }),
  scheduleCreate: (): RouteTarget => ({ tab: "schedules", scheduleSubview: "create" }),
  scheduleCreateFrom: (templateId: string): RouteTarget => ({
    tab: "schedules",
    scheduleSubview: "create",
    templateId,
  }),
  scheduleEdit: (scheduleId: string): RouteTarget => ({ tab: "schedules", scheduleSubview: "edit", scheduleId }),
  settings: (subview: SettingsSubview = "general"): RouteTarget => ({ tab: "settings", settingsSubview: subview }),
};

export function ensureCanonicalListPath() {
  const prefix = routePrefix();
  const path = appPathname();
  if (path === prefix || path === `${prefix}/`) {
    navigate(`${prefix}/catalog`, { replace: true });
  }
}

/** `/runs/{id}` -> `/runs/{id}/info` so shared links always include the detail sub-tab. */
export function ensureCanonicalDetailPath() {
  const parts = appPathParts();
  if (parts[0] === "runs" && parts[1] && !parts[2]) {
    navigate(`${routePrefix()}/runs/${parts[1]}/info`, { replace: true });
  }
}

export function onRouteChange(handler: () => void) {
  window.addEventListener("popstate", handler);
  return () => window.removeEventListener("popstate", handler);
}

/** `/settings` -> `/settings/general` so shared links always include the settings sub-tab. */
export function ensureCanonicalSettingsPath() {
  const parts = appPathParts();
  if (parts[0] === "settings" && !parts[1]) {
    navigate(`${routePrefix()}/settings/general`, { replace: true });
  }
}

export function initialRoute(): RouteState {
  ensureCanonicalListPath();
  ensureCanonicalDetailPath();
  ensureCanonicalSettingsPath();
  return parseRoute();
}

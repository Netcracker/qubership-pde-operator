import { apiJson, apiText, downloadArtifact } from "../../api/client";
import { errMsg, paginatedQuery } from "../../lib/format";
import type { UserPreferences } from "../../lib/userPreferences";
import { createFormToPayload, emptyCreateForm, emptyRetryForm, ensureKvPairs, kvPairsToText, parseKvPairs } from "../../lib/runs";
import { scheduleTriggerRef } from "../../lib/schedules";
import { templateToCreateForm } from "../../lib/templates";
import type { CreateForm, DetailSubview, LogStatus, RetryForm } from "../../lib/types";
import { routes } from "../routing";
import type { AppMessages } from "./useAppMessages";
import type { GoFn } from "./useAppRouting";

type UseRunsArgs = {
  tab: string;
  createMode: string;
  runId: string;
  templateId: string;
  scheduleId: string;
  detailSubview: string;
  go: GoFn;
  messages: AppMessages;
  preferences: UserPreferences;
};

type ArtifactLoadOpts = { quiet?: boolean; sourceUpdatedAt?: string | null };
type ArtifactLoader = {
  data: any;
  status: LogStatus;
  error: string;
  lastUpdatedAtRef: { current: string | null };
  load: (id: string, opts?: ArtifactLoadOpts) => Promise<void>;
  reset: () => void;
};
type ArtifactSpec = { subview: string; updatedField: string; artifact: ArtifactLoader };

function shouldReloadArtifact(status: LogStatus, updatedAt: string | null, lastLoadedAt: string | null): boolean {
  if (status === "loading") return false;
  if (status === "ready" && updatedAt === lastLoadedAt) return false;
  return true;
}

const fetchRunLog = (id: string) => apiText(`/runs/${id}/artifacts/log`);
const fetchRunReport = (id: string) => apiJson(`/runs/${id}/artifacts/report`);
const fetchRunOutput = (id: string) => apiJson(`/runs/${id}/output`);

function useArtifactLoader(fetchValue: (id: string) => Promise<any>): ArtifactLoader {
  const [data, setData] = React.useState<any>(null);
  const [status, setStatus] = React.useState<LogStatus>("idle");
  const [error, setError] = React.useState("");
  const lastUpdatedAtRef = React.useRef<string | null>(null);
  const loadSeqRef = React.useRef(0);

  const reset = React.useCallback(() => {
    loadSeqRef.current += 1;
    setData(null);
    setStatus("idle");
    setError("");
    lastUpdatedAtRef.current = null;
  }, []);

  const load = React.useCallback(
    async (id: string, { quiet = false, sourceUpdatedAt = null }: ArtifactLoadOpts = {}) => {
      const seq = ++loadSeqRef.current;
      setStatus((prev) => {
        if (quiet && prev === "not_ready") return prev;
        return "loading";
      });
      if (!quiet) setError("");
      try {
        const value = await fetchValue(id);
        if (seq !== loadSeqRef.current) return;
        setData(value);
        setStatus("ready");
        lastUpdatedAtRef.current = sourceUpdatedAt;
      } catch (e: any) {
        if (seq !== loadSeqRef.current) return;
        if (e?.status === 404 || e?.message === "not_found") {
          setData(null);
          setStatus("not_ready");
          return;
        }
        setStatus("error");
        setError(errMsg(e));
      }
    },
    [fetchValue],
  );

  return { data, status, error, lastUpdatedAtRef, load, reset };
}

function useArtifactSubscription(
  spec: ArtifactSpec,
  tab: string,
  runId: string,
  detailSubview: string,
  detail: any,
) {
  const { subview, updatedField, artifact } = spec;
  const { status, lastUpdatedAtRef, load } = artifact;
  React.useEffect(() => {
    if (tab !== "detail" || !runId || detailSubview !== subview || !detail || String(detail.id) !== runId) return;
    if (status === "error") return;
    const ts = detail[updatedField] ?? null;
    if (!shouldReloadArtifact(status, ts, lastUpdatedAtRef.current)) return;
    void load(runId, { quiet: status === "not_ready", sourceUpdatedAt: ts });
  }, [tab, runId, detailSubview, detail?.id, detail?.[updatedField], subview, updatedField, status, lastUpdatedAtRef, load]);
}

export function useRuns({ tab, createMode, runId, templateId, scheduleId, detailSubview, go, messages, preferences }: UseRunsArgs) {
  const { setError, setFlash } = messages;
  const [runs, setRuns] = React.useState<any[]>([]);
  const [total, setTotal] = React.useState(0);
  const [page, setPage] = React.useState(0);
  const [searchQuery, setSearchQuery] = React.useState("");
  const [debouncedSearchQuery, setDebouncedSearchQuery] = React.useState("");
  const [templateName, setTemplateName] = React.useState("");
  const [scheduleName, setScheduleName] = React.useState("");
  const lastTemplateFilterIdRef = React.useRef("");
  const lastScheduleFilterIdRef = React.useRef("");
  const [listLoading, setListLoading] = React.useState(false);
  const [detailLoading, setDetailLoading] = React.useState(false);
  const [detail, setDetail] = React.useState<any>(null);
  const detailLoadSeqRef = React.useRef(0);
  const logArtifact = useArtifactLoader(fetchRunLog);
  const reportArtifact = useArtifactLoader(fetchRunReport);
  const outputArtifact = useArtifactLoader(fetchRunOutput);
  const {
    data: logText,
    status: logStatus,
    error: logError,
    lastUpdatedAtRef: lastLogUpdatedAtRef,
    load: loadLog,
    reset: resetLog,
  } = logArtifact;
  const {
    data: report,
    status: reportStatus,
    error: reportError,
    lastUpdatedAtRef: lastReportUpdatedAtRef,
    load: loadReport,
    reset: resetReport,
  } = reportArtifact;
  const {
    data: output,
    status: outputStatus,
    error: outputError,
    lastUpdatedAtRef: lastOutputUpdatedAtRef,
    load: loadOutput,
    reset: resetOutput,
  } = outputArtifact;
  const artifactSpecs: ArtifactSpec[] = [
    { subview: "logs", updatedField: "log_updated_at", artifact: logArtifact },
    { subview: "viewer", updatedField: "report_updated_at", artifact: reportArtifact },
    { subview: "output", updatedField: "output_updated_at", artifact: outputArtifact },
  ];
  const [profileOptions, setProfileOptions] = React.useState<any[]>([]);
  const [form, setForm] = React.useState<CreateForm>(emptyCreateForm());
  const [retryForm, setRetryForm] = React.useState<RetryForm>(emptyRetryForm());
  const [submitting, setSubmitting] = React.useState(false);
  const [templateKind, setTemplateKind] = React.useState<"simple" | "declarative">("simple");
  const [declarativeContract, setDeclarativeContract] = React.useState<any | null>(null);
  const [activeTemplateId, setActiveTemplateId] = React.useState("");
  const [activeTemplateName, setActiveTemplateName] = React.useState("");
  const [formReady, setFormReady] = React.useState(!templateId);

  const resetArtifacts = React.useCallback(() => {
    resetLog();
    resetReport();
    resetOutput();
  }, [resetLog, resetReport, resetOutput]);

  const resetDetail = React.useCallback(() => {
    detailLoadSeqRef.current += 1;
    setDetail(null);
    resetArtifacts();
  }, [resetArtifacts]);

  const resetCreateForm = React.useCallback(() => {
    setForm(emptyCreateForm());
    setTemplateKind("simple");
    setDeclarativeContract(null);
    setActiveTemplateId("");
    setActiveTemplateName("");
    setFormReady(true);
  }, []);

  React.useEffect(() => {
    const t = setTimeout(() => setDebouncedSearchQuery(searchQuery), 250);
    return () => clearTimeout(t);
  }, [searchQuery]);

  const templateFilterId = tab === "list" ? templateId || "" : "";
  const scheduleFilterId = tab === "list" ? scheduleId || "" : "";
  const effectivePage = page;

  const loadRuns = React.useCallback(
    async ({ quiet = false } = {}) => {
      if (!quiet) setListLoading(true);
      try {
        const params = paginatedQuery(effectivePage);
        if (debouncedSearchQuery.trim()) params.set("q", debouncedSearchQuery.trim());
        if (templateFilterId) params.set("created_from_template_id", templateFilterId);
        if (scheduleFilterId) params.set("triggered_by", scheduleTriggerRef(scheduleFilterId));
        const data = (await apiJson(`/runs?${params}`)) as any;
        setRuns(data.items || []);
        setTotal(data.total || 0);
        if (!quiet) setError("");
      } catch (e) {
        if (!quiet) setError(errMsg(e));
      } finally {
        if (!quiet) setListLoading(false);
      }
    },
    [debouncedSearchQuery, effectivePage, scheduleFilterId, setError, templateFilterId],
  );

  const clearTemplateFilter = React.useCallback(() => {
    setPage(0);
    go(routes.runs());
  }, [go]);

  const clearScheduleFilter = React.useCallback(() => {
    setPage(0);
    go(routes.runs());
  }, [go]);

  const loadDetail = React.useCallback(
    async (id: string, { quiet = false } = {}) => {
      const seq = ++detailLoadSeqRef.current;
      if (!quiet) setDetailLoading(true);
      try {
        const data = await apiJson(`/runs/${id}`);
        if (seq !== detailLoadSeqRef.current) return null;
        setDetail(data);
        if (!quiet) setError("");
        return data;
      } catch (e) {
        if (seq !== detailLoadSeqRef.current) return null;
        if (!quiet) setError(errMsg(e));
        return null;
      } finally {
        if (seq === detailLoadSeqRef.current && !quiet) setDetailLoading(false);
      }
    },
    [setError],
  );

  const loadProfileOptions = React.useCallback(async () => {
    try {
      const data = (await apiJson("/profiles?limit=500")) as any;
      const items = data.items || [];
      setProfileOptions(items);
      setForm((prev) => {
        if (items.length && !items.some((p: any) => p.id === prev.profile_id)) {
          return { ...prev, profile_id: items[0].id };
        }
        return prev;
      });
      return items;
    } catch {
      setProfileOptions([]);
      return [];
    }
  }, []);

  const loadFromTemplate = React.useCallback(
    async (id: string) => {
      setError("");
      setFormReady(false);
      setActiveTemplateId(id);
      setActiveTemplateName("");
      try {
        const [template, profiles] = await Promise.all([
          apiJson(`/run-templates/${id}`) as Promise<any>,
          loadProfileOptions(),
        ]);
        if (template?.template_kind === "declarative") {
          setTemplateKind("declarative");
          setDeclarativeContract(template.declarative_spec || null);
          setForm(emptyCreateForm());
          setActiveTemplateName(template.name || id);
          setFormReady(true);
          return;
        }

        setTemplateKind("simple");
        setDeclarativeContract(null);
        let next = templateToCreateForm(template);
        const profileExists = profiles.some((p: any) => p.id === next.profile_id);
        if (!profileExists) {
          next = { ...next, profile_id: "default" };
          setFlash(`Profile "${template.profile_id}" is missing; remapped to default`);
        }
        setForm(next);
        setActiveTemplateName(template.name || id);
        setFormReady(true);
      } catch (e) {
        setError(errMsg(e));
        resetCreateForm();
      }
    },
    [loadProfileOptions, resetCreateForm, setError, setFlash],
  );

  const loadRetryForm = React.useCallback(
    async (id: string) => {
      setFormReady(false);
      setRetryForm(emptyRetryForm());
      try {
        const run = (await apiJson(`/runs/${id}`)) as any;
        setDetail(run);
        setRetryForm({ retry_vars: ensureKvPairs(parseKvPairs(run.retry_vars)), pde_image: "" });
        setError("");
        setFormReady(true);
      } catch (e) {
        setError(errMsg(e));
        setFormReady(true);
      }
    },
    [setError],
  );

  const openDetail = React.useCallback(
    (id: string, subview: DetailSubview = "info") => {
      resetDetail();
      go(routes.runDetail(id, subview));
    },
    [go, resetDetail],
  );

  const openRetry = React.useCallback(
    (id: string) => {
      go(routes.retry(id));
      void loadRetryForm(id);
    },
    [go, loadRetryForm],
  );

  const openFromTemplate = React.useCallback(
    (id: string) => {
      go(routes.createFromTemplate(id));
    },
    [go],
  );

  const handleDownload = React.useCallback(
    async (id: string, kind: string) => {
      setError("");
      try {
        await downloadArtifact(id, kind);
      } catch (e) {
        setError(errMsg(e));
      }
    },
    [setError],
  );

  const cancelRun = React.useCallback(
    async (id: string) => {
      setError("");
      try {
        await apiJson(`/runs/${id}/cancel`, { method: "POST" });
        setFlash("Cancel requested");
        if (tab === "detail") await loadDetail(id);
        else await loadRuns();
      } catch (e) {
        setError(errMsg(e));
      }
    },
    [loadDetail, loadRuns, setError, setFlash, tab],
  );

  const submitCreate = React.useCallback(async (declarativeValues?: Record<string, any>) => {
    setSubmitting(true);
    setError("");
    try {
      if (createMode === "retry") {
        const run = (await apiJson(`/runs/${runId}/retry`, {
          method: "POST",
          body: JSON.stringify({
            retry_vars: kvPairsToText(retryForm.retry_vars),
            pde_image: retryForm.pde_image.trim() || null,
          }),
        })) as any;
        setFlash("Retry started");
        openDetail(String(run.id));
      } else {
        if (templateKind === "declarative") {
          const tplId = activeTemplateId || templateId || "";
          await apiJson(`/run-templates/${tplId}/declarative-runs`, {
            method: "POST",
            body: JSON.stringify({ values: declarativeValues || {} }),
          });
        } else {
          await apiJson("/runs", {
            method: "POST",
            body: JSON.stringify({
              ...createFormToPayload(form),
              created_from_template_id: activeTemplateId || templateId || null,
            }),
          });
        }
        setFlash("Run created");
        setPage(0);
        go(routes.runs());
        await loadRuns();
      }
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setSubmitting(false);
    }
  }, [
    activeTemplateId,
    createMode,
    form,
    go,
    loadRuns,
    openDetail,
    retryForm,
    runId,
    setError,
    setFlash,
    templateKind,
    templateId,
  ]);

  React.useEffect(() => {
    if (tab === "list") loadRuns();
  }, [tab, loadRuns]);

  React.useEffect(() => {
    if (tab !== "list") return;
    if (lastTemplateFilterIdRef.current !== templateFilterId) {
      lastTemplateFilterIdRef.current = templateFilterId;
      setPage(0);
    }
    if (lastScheduleFilterIdRef.current !== scheduleFilterId) {
      lastScheduleFilterIdRef.current = scheduleFilterId;
      setPage(0);
    }
  }, [tab, templateFilterId, scheduleFilterId]);

  // List filters are labelled with the template/schedule name; fall back to the id when it is gone.
  React.useEffect(() => {
    if (tab !== "list" || !templateId) setTemplateName("");
    if (tab !== "list" || !scheduleId) setScheduleName("");
    if (tab !== "list") return;

    let cancelled = false;
    const resolveName = async (url: string, id: string, setName: (value: string) => void) => {
      try {
        const entity = (await apiJson(url)) as any;
        if (!cancelled) setName(entity?.name || id);
      } catch {
        if (!cancelled) setName(id);
      }
    };
    if (templateId) void resolveName(`/run-templates/${templateId}`, templateId, setTemplateName);
    if (scheduleId) void resolveName(`/schedules/${scheduleId}`, scheduleId, setScheduleName);

    return () => {
      cancelled = true;
    };
  }, [tab, templateId, scheduleId]);

  React.useEffect(() => {
    if (tab === "detail" && runId) loadDetail(runId);
  }, [tab, runId, loadDetail]);

  React.useEffect(() => {
    if (tab !== "detail" || !runId) return;
    setDetail(null);
    resetArtifacts();
  }, [runId, resetArtifacts]);

  const [logSpec, reportSpec, outputSpec] = artifactSpecs;
  useArtifactSubscription(logSpec, tab, runId, detailSubview, detail);
  useArtifactSubscription(reportSpec, tab, runId, detailSubview, detail);
  useArtifactSubscription(outputSpec, tab, runId, detailSubview, detail);

  React.useLayoutEffect(() => {
    if (tab === "create" && createMode === "create" && templateId) {
      setFormReady(false);
    }
  }, [tab, createMode, templateId]);

  React.useEffect(() => {
    if (tab === "create" && createMode === "create" && templateId) {
      void loadFromTemplate(templateId);
    }
  }, [tab, createMode, templateId, loadFromTemplate]);

  React.useEffect(() => {
    if (tab === "create" && createMode === "create" && !templateId) loadProfileOptions();
  }, [tab, createMode, templateId, loadProfileOptions]);

  React.useEffect(() => {
    if (!preferences.autoRefresh) return;
    const timer = setInterval(() => {
      void (async () => {
        if (tab === "list") {
          loadRuns({ quiet: true });
          return;
        }
        if (tab === "detail" && runId) {
          const data = await loadDetail(runId, { quiet: true });
          if (!data) return;
          const spec = artifactSpecs.find((item) => item.subview === detailSubview);
          if (!spec) return;
          const { artifact } = spec;
          const ts = data[spec.updatedField] ?? null;
          if (shouldReloadArtifact(artifact.status, ts, artifact.lastUpdatedAtRef.current)) {
            void artifact.load(runId, { quiet: true, sourceUpdatedAt: ts });
          }
        }
      })();
    }, preferences.autoRefreshIntervalMs);
    return () => clearInterval(timer);
  }, [
    preferences.autoRefresh,
    preferences.autoRefreshIntervalMs,
    tab,
    runId,
    detailSubview,
    logStatus,
    reportStatus,
    outputStatus,
    loadRuns,
    loadDetail,
    loadLog,
    loadReport,
    loadOutput,
  ]);

  return {
    runs,
    total,
    page,
    searchQuery,
    templateFilter: templateFilterId,
    templateName,
    scheduleFilter: scheduleFilterId,
    scheduleName,
    listLoading,
    detailLoading,
    detail,
    logText,
    logStatus,
    logError,
    report,
    reportStatus,
    reportError,
    output,
    outputStatus,
    outputError,
    profileOptions,
    form,
    retryForm,
    submitting,
    formReady,
    templateKind,
    declarativeContract,
    activeTemplateId,
    activeTemplateName,
    setPage,
    setSearchQuery,
    clearTemplateFilter,
    clearScheduleFilter,
    setForm,
    setRetryForm,
    resetCreateForm,
    loadRuns,
    loadProfileOptions,
    loadFromTemplate,
    loadRetryForm,
    openDetail,
    openRetry,
    openFromTemplate,
    handleDownload,
    cancelRun,
    submitCreate,
  };
}

export type RunsState = ReturnType<typeof useRuns>;

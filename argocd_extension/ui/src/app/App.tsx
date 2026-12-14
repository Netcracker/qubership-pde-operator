import { apiJson } from "../api/client";
import { CatalogView } from "../components/views/CatalogView";
import { CreateView } from "../components/views/CreateView";
import { DetailView } from "../components/views/DetailView";
import { ListView } from "../components/views/ListView";
import { LoginView } from "../components/views/LoginView";
import { ProfilesView } from "../components/views/ProfilesView";
import { SchedulesView } from "../components/views/SchedulesView";
import { SettingsView } from "../components/views/SettingsView";
import { Btn, StatusMessage, TabBar } from "../components/ui";
import { getHost } from "../host/registry";
import type { Tab } from "../lib/types";
import { appPathname, hrefFor, pathFor, routes, type RouteTarget } from "./routing";
import { useAppMessages } from "./hooks/useAppMessages";
import { useAppRouting, type RouteSideEffects } from "./hooks/useAppRouting";
import { useAuth } from "./hooks/useAuth";
import { useCatalog } from "./hooks/useCatalog";
import { useProfiles } from "./hooks/useProfiles";
import { useRuns } from "./hooks/useRuns";
import { useSchedules } from "./hooks/useSchedules";
import { useSettings } from "./hooks/useSettings";
import { useUserPreferences } from "./hooks/useUserPreferences";

function AuthStatusScreen(props: { text: string; onRetry?: () => void }) {
  return (
    <div className="pde-ext">
      <div className="pde-shell">
        <div className="pde-auth-status">
          <p>{props.text}</p>
          {props.onRetry ? <Btn onClick={props.onRetry}>Retry</Btn> : null}
        </div>
      </div>
    </div>
  );
}

export function PdeExtensionApp(_props: unknown) {
  const auth = useAuth();
  if (auth.status === "loading") return <AuthStatusScreen text="Connecting to PDE Operator..." />;
  if (auth.status === "error") {
    return <AuthStatusScreen text="Cannot reach the PDE Operator API." onRetry={auth.retry} />;
  }
  if (auth.status === "unauthenticated") return <LoginView />;
  return <OperatorShell username={auth.username} canWrite={auth.canWrite} />;
}

function OperatorShell(props: { username: string; canWrite: boolean }) {
  const host = getHost();
  const messages = useAppMessages();
  const effectsRef = React.useRef<RouteSideEffects>({
    onCreateRoute: () => {},
    onCatalogCreateRoute: () => {},
    onCatalogEditRoute: () => {},
    onProfilesCreateRoute: () => {},
    onProfilesEditRoute: () => {},
    onSchedulesCreateRoute: () => {},
    onSchedulesEditRoute: () => {},
    onRetryRoute: () => {},
    onSettingsRoute: () => {},
  });

  const routing = useAppRouting(effectsRef);
  const { tab, createMode, runId, templateId, profileSubview, catalogSubview, scheduleSubview, scheduleId, detailSubview, setProfileSubview, setCatalogSubview, go } =
    routing;

  const userPreferences = useUserPreferences();
  const runs = useRuns({ tab, createMode, runId, templateId, scheduleId, detailSubview, go, messages, preferences: userPreferences.preferences });
  const catalog = useCatalog({ tab, catalogSubview, go, messages });
  const profiles = useProfiles({
    tab,
    profileSubview,
    go,
    messages,
    onProfilesChanged: runs.loadProfileOptions,
  });
  const schedules = useSchedules({ tab, scheduleSubview, go, messages });
  const settings = useSettings({ messages, preferences: userPreferences });
  const canWrite = props.canWrite;
  const adminMode = canWrite && userPreferences.preferences.adminMode;
  const [loggingOut, setLoggingOut] = React.useState(false);
  const { setError } = messages;
  const logout = React.useCallback(async () => {
    setLoggingOut(true);
    try {
      await apiJson("/auth/logout", { method: "POST" });
    } catch (e: any) {
      setError(
        typeof e?.status === "number" ? `Log out failed (HTTP ${e.status}).` : "Cannot reach the PDE Operator API.",
      );
      return;
    } finally {
      setLoggingOut(false);
    }
    window.location.assign(`${host.routePrefix}/`);
  }, [host, setError]);

  const routeForTab = React.useCallback(
    (next: Tab): RouteTarget => {
      if (next === "catalog") return routes.catalogList();
      if (next === "create") return routes.create();
      if (next === "detail") return routes.runDetail(runId, detailSubview);
      if (next === "list") return routes.runs();
      if (next === "profiles") return routes.profiles();
      if (next === "schedules") return routes.schedules();
      return routes.settings();
    },
    [runId, detailSubview],
  );

  React.useEffect(() => {
    if (canWrite) return;
    if (tab === "create" || tab === "profiles") {
      go(routes.catalogList(), { replace: true });
      return;
    }
    if (tab === "catalog" && catalogSubview !== "list") {
      catalog.resetTemplateForm();
      go(routes.catalogList(), { replace: true });
    }
  }, [canWrite, tab, catalogSubview, go, catalog.resetTemplateForm]);

  React.useEffect(() => {
    if (adminMode) return;
    if (tab === "profiles") {
      go(routes.catalogList(), { replace: true });
      return;
    }
    if (tab === "schedules" && scheduleSubview !== "list") {
      go(routes.schedules(), { replace: true });
      return;
    }
    if (tab === "catalog" && catalogSubview !== "list") {
      catalog.resetTemplateForm();
      go(routes.catalogList(), { replace: true });
    }
  }, [adminMode, tab, catalogSubview, scheduleSubview, go, catalog.resetTemplateForm]);

  effectsRef.current = {
    onCreateRoute: runs.resetCreateForm,
    onCatalogCreateRoute: catalog.resetTemplateForm,
    onCatalogEditRoute: async (id: string) => {
      const ok = await catalog.loadForEdit(id);
      if (!ok && appPathname() === pathFor(routes.catalogEdit(id))) {
        go(routes.catalogList(), { replace: true });
      }
    },
    onProfilesCreateRoute: profiles.resetProfileForm,
    onProfilesEditRoute: profiles.loadProfileForEdit,
    onSchedulesCreateRoute: (tplId: string) => {
      schedules.resetScheduleForm();
      if (tplId) void schedules.loadFromTemplate(tplId);
    },
    onSchedulesEditRoute: (id: string) => {
      void schedules.loadScheduleForEdit(id);
    },
    onRetryRoute: runs.loadRetryForm,
    onSettingsRoute: settings.resetSettingsForm,
  };

  return (
    <div className="pde-ext">
      <div className="pde-shell">
        {host.kind === "standalone" ? (
          <header className="pde-header pde-account-bar">
            <span className="pde-account-user">{props.username}</span>
            <span className="pde-account-sep" aria-hidden="true">|</span>
            <Btn small onClick={logout} disabled={loggingOut}>
              Log out
            </Btn>
          </header>
        ) : null}

        <TabBar
          tab={tab}
          detailEnabled={!!runId}
          adminMode={adminMode}
          canWrite={canWrite}
          hrefForTab={(next) => hrefFor(routeForTab(next))}
          onTab={(next) => {
            if (next === "catalog") catalog.resetTemplateForm();
            else if (next === "create") {
              if (!canWrite) return;
              runs.resetCreateForm();
            } else if (next === "profiles") {
              if (!adminMode) return;
              profiles.resetProfileForm();
            } else if (next === "schedules") schedules.resetScheduleForm();
            else if (next === "settings") settings.resetSettingsForm();
            go(routeForTab(next));
          }}
        />

        <StatusMessage kind="flash" text={messages.flash} onDismiss={messages.clearFlash} />
        <StatusMessage kind="error" text={messages.error} onDismiss={messages.clearError} />

        {tab === "catalog" ? (
          <CatalogView
            subview={catalogSubview}
            adminMode={adminMode}
            canWrite={canWrite}
            templates={catalog.items}
            total={catalog.total}
            page={catalog.page}
            loading={catalog.loading}
            formReady={catalog.formReady}
            query={catalog.query}
            tagFilter={catalog.tagFilter}
            templateForm={catalog.templateForm}
            profiles={catalog.profiles}
            submitting={catalog.submitting}
            onQuery={catalog.setQuery}
            onTagFilter={catalog.setTagFilter}
            onSubview={(next) => {
              if (!adminMode && next !== "list") return;
              if (next === "list") {
                catalog.resetTemplateForm();
                go(routes.catalogList());
              } else if (next === "create") {
                catalog.resetTemplateForm();
                go(routes.catalogCreate());
              } else {
                setCatalogSubview(next);
              }
            }}
            onPage={catalog.setPage}
            onRefresh={() => catalog.loadList()}
            onOpen={catalog.openCreateRun}
            onHistory={catalog.openHistory}
            onSchedule={schedules.openScheduleCreate}
            onEdit={catalog.openEdit}
            onClone={catalog.cloneTemplate}
            cloningId={catalog.cloningId}
            onDelete={catalog.deleteTemplate}
            uploadingDeclarative={catalog.uploadingDeclarative}
            onUploadDeclarativeTemplate={catalog.uploadDeclarativeTemplate}
            onForm={catalog.setTemplateForm}
            onSubmitCreate={() => catalog.submitTemplate("create")}
            onSubmitUpdate={() => catalog.submitTemplate("edit")}
          />
        ) : null}

        {tab === "list" ? (
          <ListView
            runs={runs.runs}
            total={runs.total}
            page={runs.page}
            searchQuery={runs.searchQuery}
            templateFilter={runs.templateFilter}
            templateName={runs.templateName}
            scheduleFilter={runs.scheduleFilter}
            scheduleName={runs.scheduleName}
            loading={runs.listLoading}
            canWrite={canWrite}
            onSearch={(v) => {
              runs.setPage(0);
              runs.setSearchQuery(v);
            }}
            onClearTemplate={runs.clearTemplateFilter}
            onClearSchedule={runs.clearScheduleFilter}
            onPage={runs.setPage}
            onRefresh={() => runs.loadRuns()}
            onOpen={runs.openDetail}
            onCancel={runs.cancelRun}
            onRetry={runs.openRetry}
          />
        ) : null}

        {tab === "detail" ? (
          <DetailView
            detail={runs.detail}
            loading={runs.detailLoading}
            adminMode={adminMode}
            canWrite={canWrite}
            subview={detailSubview}
            logText={runs.logText}
            logStatus={runs.logStatus}
            logError={runs.logError}
            report={runs.report}
            reportStatus={runs.reportStatus}
            reportError={runs.reportError}
            onRefresh={() => {
              if (!runId) return;
              void runs.loadDetail(runId).then((data) => {
                if (detailSubview === "logs") void runs.loadLog(runId, { sourceUpdatedAt: data?.log_updated_at ?? null });
                if (detailSubview === "viewer") void runs.loadReport(runId, { sourceUpdatedAt: data?.report_updated_at ?? null });
              });
            }}
            onSubview={(next) => go(routes.runDetail(runId, next))}
            onOpenRetryOf={runs.openDetail}
            onOpenFromTemplate={runs.openFromTemplate}
            onCancel={runs.cancelRun}
            onRetry={runs.openRetry}
            onDownload={runs.handleDownload}
          />
        ) : null}

        {tab === "create" && canWrite ? (
          <CreateView
            mode={createMode}
            form={runs.form}
            retryForm={runs.retryForm}
            profiles={runs.profileOptions}
            submitting={runs.submitting}
            formReady={runs.formReady}
            templateId={runs.activeTemplateId || templateId}
            templateName={runs.activeTemplateName}
            templateKind={runs.templateKind}
            declarativeContract={runs.declarativeContract}
            adminMode={adminMode}
            onForm={runs.setForm}
            onRetryForm={runs.setRetryForm}
            onSubmit={runs.submitCreate}
          />
        ) : null}

        {tab === "profiles" && adminMode ? (
          <ProfilesView
            subview={profileSubview}
            profiles={profiles.profileItems}
            total={profiles.profileTotal}
            page={profiles.profilePage}
            loading={profiles.profileLoading}
            profileForm={profiles.profileForm}
            formReady={profiles.profileFormReady}
            submitting={profiles.profileSubmitting}
            onSubview={(next) => {
              if (next === "list") {
                profiles.resetProfileForm();
                go(routes.profiles());
              } else if (next === "create") {
                profiles.resetProfileForm();
                go(routes.profileCreate());
              } else {
                setProfileSubview(next);
              }
            }}
            onPage={profiles.setProfilePage}
            onRefresh={() => profiles.loadProfileList()}
            onEdit={profiles.openProfileEdit}
            onDelete={profiles.deleteProfile}
            onForm={profiles.setProfileForm}
            onSubmitCreate={() => profiles.submitProfile("create")}
            onSubmitUpdate={() => profiles.submitProfile("edit")}
          />
        ) : null}

        {tab === "schedules" ? (
          <SchedulesView
            subview={scheduleSubview}
            items={schedules.items}
            total={schedules.total}
            page={schedules.page}
            loading={schedules.loading}
            formReady={schedules.formReady}
            form={schedules.form}
            submitting={schedules.submitting}
            profiles={schedules.profiles}
            timezones={schedules.timezones}
            declarativeContract={schedules.declarativeContract}
            preview={schedules.preview}
            previewError={schedules.previewError}
            adminMode={adminMode}
            onSubview={(next) => {
              if (next === "list") {
                schedules.resetScheduleForm();
                go(routes.schedules());
              } else {
                schedules.openScheduleCreate();
              }
            }}
            onPage={schedules.setPage}
            onRefresh={() => schedules.loadList()}
            onEdit={schedules.openScheduleEdit}
            onDelete={schedules.deleteSchedule}
            onToggleEnabled={schedules.toggleEnabled}
            onRunNow={schedules.runNow}
            onHistory={schedules.openScheduleHistory}
            onOpenRun={(rid) => runs.openDetail(rid)}
            onForm={schedules.setForm}
            onSubmitCreate={(declarativeValues) => schedules.submitSchedule("create", declarativeValues)}
            onSubmitUpdate={(declarativeValues) => schedules.submitSchedule("edit", declarativeValues)}
          />
        ) : null}

        {tab === "settings" ? (
          <SettingsView
            preferences={settings.preferences}
            cleanupForm={settings.cleanupForm}
            submitting={settings.cleanupSubmitting}
            result={settings.cleanupResult}
            importSubmitting={settings.importSubmitting}
            importResult={settings.importResult}
            canWrite={canWrite}
            onAdminMode={settings.setAdminMode}
            onAutoRefresh={settings.setAutoRefresh}
            onAutoRefreshIntervalMs={settings.setAutoRefreshIntervalMs}
            onCleanupForm={settings.setCleanupForm}
            onSubmitCleanup={settings.submitCleanup}
            onImportConfig={settings.importConfig}
            onClearStoredState={settings.clearStoredState}
          />
        ) : null}
      </div>
    </div>
  );
}

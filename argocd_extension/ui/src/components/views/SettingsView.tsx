import React from "react";
import type { RepositoriesState } from "../../app/hooks/useRepositories";
import { hrefFor, routes } from "../../app/routing";
import type { CleanupForm, SettingsSubview } from "../../lib/types";
import type { UserPreferences } from "../../lib/userPreferences";
import { Btn, TabLink } from "../ui";
import { RepositoriesSettings } from "./RepositoriesSettings";

const SETTINGS_TABS: { id: SettingsSubview; label: string; requiresWrite: boolean }[] = [
  { id: "general", label: "General", requiresWrite: false },
  { id: "import-export", label: "Import/Export", requiresWrite: true },
  { id: "repositories", label: "Repositories", requiresWrite: false },
];

function visibleSettingsTabs(canWrite: boolean) {
  return SETTINGS_TABS.filter((tab) => canWrite || !tab.requiresWrite);
}

function SettingsRow(props: { label: string; description?: string; alwaysShowDescription?: boolean; children: any }) {
  const tooltip = props.alwaysShowDescription ? undefined : props.description;

  return (
    <div className="pde-settings-row">
      <div className="pde-settings-row-main" title={tooltip}>
        <span className="pde-settings-row-label">{props.label}</span>
        <div className="pde-settings-row-control">{props.children}</div>
      </div>
      {props.alwaysShowDescription && props.description ? (
        <p className="pde-settings-row-desc pde-settings-row-desc-visible">{props.description}</p>
      ) : null}
    </div>
  );
}

function SettingsSwitch(props: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <label className="pde-settings-switch">
      <input
        type="checkbox"
        checked={props.checked}
        aria-label={props.label}
        onChange={(e: any) => props.onChange(e.target.checked)}
      />
      <span className="pde-settings-switch-slider" aria-hidden="true" />
    </label>
  );
}

function SettingsTabBar(props: {
  tabs: { id: SettingsSubview; label: string }[];
  subview: SettingsSubview;
  onSubview: (next: SettingsSubview) => void;
}) {
  return (
    <nav className="pde-tabs pde-settings-tabs">
      {props.tabs.map((tab) => (
        <TabLink
          key={tab.id}
          href={hrefFor(routes.settings(tab.id))}
          active={props.subview === tab.id}
          onClick={() => props.onSubview(tab.id)}
        >
          {tab.label}
        </TabLink>
      ))}
    </nav>
  );
}

export function SettingsView(props: {
  subview: SettingsSubview;
  preferences: UserPreferences;
  repositories: RepositoriesState;
  cleanupForm: CleanupForm;
  submitting: boolean;
  result: string;
  importSubmitting?: boolean;
  importResult?: string;
  exportSubmitting?: boolean;
  canWrite?: boolean;
  onSubview: (next: SettingsSubview) => void;
  onAdminMode: (v: boolean) => void;
  onAutoRefresh: (v: boolean) => void;
  onAutoRefreshIntervalMs: (v: number) => void;
  onCleanupForm: (form: CleanupForm) => void;
  onSubmitCleanup: () => void;
  onImportConfig?: (file: File, mode: "merge" | "replace") => void;
  onExportConfig?: () => void;
  onClearStoredState: () => void;
}) {
  const {
    preferences,
    cleanupForm,
    submitting,
    result,
    importSubmitting = false,
    importResult = "",
    exportSubmitting = false,
    canWrite = true,
  } = props;
  const importInputRef = React.useRef<HTMLInputElement>(null);
  const importModeRef = React.useRef<"merge" | "replace">("merge");
  const tabs = visibleSettingsTabs(canWrite);
  const effectiveSubview: SettingsSubview = tabs.some((tab) => tab.id === props.subview)
    ? props.subview
    : "general";

  return (
    <section className="pde-settings">
      <SettingsTabBar tabs={tabs} subview={effectiveSubview} onSubview={props.onSubview} />

      {effectiveSubview === "general" ? (
        <>
          <div className="pde-settings-section">
            <h2 className="pde-settings-section-title">General</h2>
            <div className="pde-settings-rows">
              {canWrite ? (
                <SettingsRow
                  label="Admin Mode"
                  description="Show template management, profiles, and other advanced controls."
                >
                  <SettingsSwitch checked={preferences.adminMode} onChange={props.onAdminMode} label="Admin Mode" />
                </SettingsRow>
              ) : null}

              <SettingsRow label="Auto Refresh" description="Automatically refresh list and run detail views on an interval.">
                <SettingsSwitch checked={preferences.autoRefresh} onChange={props.onAutoRefresh} label="Auto Refresh" />
              </SettingsRow>

              <SettingsRow label="Auto Refresh Interval (ms)" description="Polling interval for auto refresh. Allowed range: 1000–300000 ms.">
                <input
                  className="pde-input pde-settings-input"
                  type="number"
                  min={1000}
                  max={300000}
                  step={500}
                  value={preferences.autoRefreshIntervalMs}
                  onChange={(e: any) => props.onAutoRefreshIntervalMs(Number(e.target.value))}
                />
              </SettingsRow>

              <SettingsRow label="Reset UI state" description="Reset UI preferences saved in this browser (settings above).">
                <Btn onClick={props.onClearStoredState} icon="trash">
                  Clear
                </Btn>
              </SettingsRow>
            </div>
          </div>

          {canWrite ? (
            <div className="pde-settings-section">
              <h2 className="pde-settings-section-title">Cleanup</h2>
              <div className="pde-settings-rows">
                <SettingsRow
                  label="Manual cleanup"
                  description="Remove runs older than N days and their artifacts."
                  alwaysShowDescription
                >
                  <form
                    className="pde-settings-cleanup-form"
                    onSubmit={(e: any) => {
                      e.preventDefault();
                      props.onSubmitCleanup();
                    }}
                  >
                    <input
                      className="pde-input pde-settings-input pde-settings-input-days"
                      type="number"
                      min={0}
                      step={1}
                      value={cleanupForm.older_than_days}
                      required
                      aria-label="Older than (days)"
                      onChange={(e: any) => props.onCleanupForm({ older_than_days: Number(e.target.value) })}
                    />
                    <span className="pde-settings-input-suffix">days</span>
                    <Btn primary type="submit" disabled={submitting}>
                      {submitting ? "Cleaning..." : "Run cleanup"}
                    </Btn>
                  </form>
                </SettingsRow>
              </div>
              {result ? <p className="pde-settings-result">{result}</p> : null}
            </div>
          ) : null}
        </>
      ) : null}

      {effectiveSubview === "import-export" ? (
        <>
          <div className="pde-settings-section">
            <h2 className="pde-settings-section-title">Config import</h2>
            <div className="pde-settings-rows">
              <SettingsRow
                label="Load configs"
                description="Import a multi-document YAML with Profile, SimpleRunTemplate, ScheduledRun, and/or `.ui-variables` declarative templates. Merge upserts profiles, templates carrying an `id`, and schedules; templates without an `id` are added. Replace wipes templates and non-default profiles first (default profile is kept)."
                alwaysShowDescription
              >
                <div className="pde-settings-cleanup-form">
                  <Btn
                    onClick={() => {
                      importModeRef.current = "merge";
                      importInputRef.current?.click();
                    }}
                    disabled={importSubmitting || !props.onImportConfig}
                    icon="upload"
                  >
                    {importSubmitting ? "Loading..." : "Merge"}
                  </Btn>
                  <Btn
                    onClick={() => {
                      importModeRef.current = "replace";
                      importInputRef.current?.click();
                    }}
                    disabled={importSubmitting || !props.onImportConfig}
                    icon="sync"
                  >
                    {importSubmitting ? "Loading..." : "Replace all & load"}
                  </Btn>
                  <input
                    ref={importInputRef}
                    type="file"
                    accept=".yaml,.yml"
                    style={{ display: "none" }}
                    onChange={(e: any) => {
                      const file: File | undefined = e.target.files?.[0];
                      if (!file || !props.onImportConfig) return;
                      props.onImportConfig(file, importModeRef.current);
                      e.target.value = "";
                    }}
                  />
                </div>
              </SettingsRow>
            </div>
            {importResult ? <p className="pde-settings-result">{importResult}</p> : null}
          </div>

          <div className="pde-settings-section">
            <h2 className="pde-settings-section-title">Config export</h2>
            <div className="pde-settings-rows">
              <SettingsRow
                label="Download config"
                description="Export profiles, simple run templates, and schedules as a multi-document YAML that Config import accepts. Declarative templates and external secrets are not included; simple template secure vars are exported as stored and schedule secure vars as [MASKED] placeholders."
                alwaysShowDescription
              >
                <Btn
                  onClick={() => props.onExportConfig?.()}
                  disabled={exportSubmitting || !props.onExportConfig}
                  icon="download"
                >
                  {exportSubmitting ? "Loading..." : "Export YAML"}
                </Btn>
              </SettingsRow>
            </div>
          </div>
        </>
      ) : null}

      {effectiveSubview === "repositories" ? (
        <RepositoriesSettings repositories={props.repositories} canWrite={canWrite} />
      ) : null}
    </section>
  );
}

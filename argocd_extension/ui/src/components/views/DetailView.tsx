import { hrefFor, routes } from "../../app/routing";
import { DETAIL_SUBVIEWS, type DetailSubview, type LogStatus } from "../../lib/types";
import { ansiToHtml } from "../../lib/ansi";
import { fmt, fmtDuration, fmtTemplateRef, parseRunProgress, scrollLogToEnd } from "../../lib/format";
import { canCancel, canRetry } from "../../lib/runs";
import { isScheduledRun, scheduleIdFromTrigger } from "../../lib/schedules";
import { PipelineViewer } from "../pipeline-viewer/PipelineViewer";
import { DetailMetaCard, FoldCard, MetaItem, MetaSubsection, PipelineDataCard, VarsCard } from "../RunParamsCards";
import { Badge, Btn, FinishCodeBadge, NavLink, ProgressBar, TabLink } from "../ui";

function LogConsole({ text, logStatus }: { text: string; logStatus: LogStatus }) {
  const ref = React.useRef<HTMLPreElement>(null);
  const html = React.useMemo(() => ansiToHtml(text || ""), [text]);

  React.useEffect(() => {
    if (logStatus !== "ready" || !text) return;
    scrollLogToEnd(() => ref.current);
  }, [text, logStatus]);

  return <pre ref={ref} className="pde-log" dangerouslySetInnerHTML={{ __html: html }} />;
}

function OutputYaml({ content }: { content?: string | null }) {
  if (!content) return <span className="pde-muted">—</span>;
  return <pre className="pde-pv-detail-code pde-output-yaml">{content}</pre>;
}

function ToolbarSep() {
  return (
    <span className="pde-tab-sep" aria-hidden="true">
      |
    </span>
  );
}

const DETAIL_TAB_LABELS: Record<DetailSubview, string> = {
  info: "Info",
  logs: "Logs",
  viewer: "Viewer",
  output: "Output",
};

function DetailTabBar(props: {
  subview: DetailSubview;
  runId: string;
  onSubview: (s: DetailSubview) => void;
}) {
  const items = DETAIL_SUBVIEWS.map((id) => ({ id, label: DETAIL_TAB_LABELS[id] }));
  return (
    <nav className="pde-tabs pde-detail-tabs">
      {items.map((item) => (
        <TabLink
          key={item.id}
          href={hrefFor(routes.runDetail(props.runId, item.id))}
          active={props.subview === item.id}
          onClick={() => props.onSubview(item.id)}
        >
          {item.label}
        </TabLink>
      ))}
    </nav>
  );
}

export function DetailView(props: {
  detail: any;
  loading: boolean;
  adminMode?: boolean;
  canWrite?: boolean;
  subview: DetailSubview;
  logText: string;
  logStatus: LogStatus;
  logError: string;
  report: any;
  reportStatus: LogStatus;
  reportError: string;
  output: any;
  outputStatus: LogStatus;
  outputError: string;
  onSubview: (s: DetailSubview) => void;
  onOpenRetryOf: (id: string) => void;
  onOpenFromTemplate: (id: string) => void;
  onCancel: (id: string) => void;
  onRetry: (id: string) => void;
  onDownload: (runId: string, kind: string) => void;
}) {
  const { detail, loading, logText, logStatus, logError, subview, adminMode = false, canWrite = true } = props;

  if (!detail && loading) return <p className="pde-muted">Loading run...</p>;
  if (!detail) return <p className="pde-muted">Select a run from the list.</p>;

  const hasRetryVars = !!detail.retry_vars?.trim();
  const progress = parseRunProgress(detail.progress_json);
  const hasOutput = !!(
    props.output &&
    (props.output.params_yaml || props.output.params_secure_yaml || props.output.has_output_files)
  );

  return (
    <section>
      <div className="pde-toolbar">
        <h1 className="pde-detail-title">
          Run <span className="pde-mono">{String(detail.id)}</span>
          <Badge status={detail.status} />
          {progress ? <ProgressBar progress={progress} compact /> : null}
        </h1>
        <div className="pde-toolbar-right">
          {adminMode ? (
            <>
              <Btn onClick={() => props.onDownload(String(detail.id), "log")} icon="file-alt">
                Log
              </Btn>
              <Btn onClick={() => props.onDownload(String(detail.id), "state")} icon="database">
                State
              </Btn>
            </>
          ) : null}
          <Btn onClick={() => props.onDownload(String(detail.id), "x_debug")} icon="bug">
            {adminMode ? "x_debug" : "Get troubleshooting package"}
          </Btn>
          {adminMode ? (
            <Btn onClick={() => props.onDownload(String(detail.id), "report")} icon="file">
              Report
            </Btn>
          ) : null}
          <ToolbarSep />
          {canWrite ? (
            <>
              <Btn onClick={() => props.onCancel(String(detail.id))} disabled={!canCancel(detail)} icon="times-circle">
                Cancel
              </Btn>
              <Btn
                onClick={() => props.onRetry(String(detail.id))}
                href={hrefFor(routes.retry(String(detail.id)))}
                disabled={!canRetry(detail)}
                icon="redo"
              >
                Retry
              </Btn>
            </>
          ) : null}
        </div>
      </div>

      <DetailTabBar subview={subview} runId={String(detail.id)} onSubview={props.onSubview} />

      {subview === "info" ? (
        <div className="pde-detail-sections">
          <DetailMetaCard>
            <MetaSubsection>
              <MetaItem label="Name">{detail.name || "—"}</MetaItem>
              <MetaItem label="Status">
                <span className="pde-status-badges">
                  <Badge status={detail.status} />
                  {detail.finish_code ? (
                    <FinishCodeBadge code={detail.finish_code} message={detail.finish_message} />
                  ) : null}
                </span>
              </MetaItem>
              <MetaItem label="Profile">{detail.profile_id || "—"}</MetaItem>
              <MetaItem label="PDE image" wide>
                <span className="pde-mono pde-wrap">{detail.pde_image || "—"}</span>
              </MetaItem>
            </MetaSubsection>

            <MetaSubsection>
              <MetaItem label="Created">
                <span className="pde-mono">{fmt(detail.created_at)}</span>
              </MetaItem>
              <MetaItem label="Started">
                <span className="pde-mono">{fmt(detail.started_at)}</span>
              </MetaItem>
              <MetaItem label="Finished">
                <span className="pde-mono">{fmt(detail.finished_at)}</span>
              </MetaItem>
              <MetaItem label="Duration">
                <span className="pde-mono">{fmtDuration(detail)}</span>
              </MetaItem>
            </MetaSubsection>

            <MetaSubsection>
              <MetaItem label="Dry run">{detail.is_dry_run ? "true" : "false"}</MetaItem>
              <MetaItem label="Log level">{detail.log_level || "—"}</MetaItem>
            </MetaSubsection>

            <MetaSubsection>
              <MetaItem label="From template">
                {detail.created_from_template_id ? (
                  <NavLink
                    className="pde-mono pde-wrap"
                    href={hrefFor(routes.createFromTemplate(String(detail.created_from_template_id)))}
                    onClick={() => props.onOpenFromTemplate(String(detail.created_from_template_id))}
                  >
                    {fmtTemplateRef(detail.created_from_template_id, detail.created_from_template_name)}
                  </NavLink>
                ) : (
                  "—"
                )}
              </MetaItem>
              <MetaItem label="Triggered by">
                {isScheduledRun(detail.triggered_by) ? (
                  <span className="pde-mono pde-wrap" title={String(detail.triggered_by)}>
                    schedule {scheduleIdFromTrigger(detail.triggered_by)}
                  </span>
                ) : (
                  detail.triggered_by || "—"
                )}
              </MetaItem>
              <MetaItem label="Retry of">
                {detail.retry_of_run_id ? (
                  <NavLink
                    className="pde-mono pde-wrap"
                    href={hrefFor(routes.runDetail(String(detail.retry_of_run_id)))}
                    onClick={() => props.onOpenRetryOf(String(detail.retry_of_run_id))}
                  >
                    {String(detail.retry_of_run_id)}
                  </NavLink>
                ) : (
                  "—"
                )}
              </MetaItem>
            </MetaSubsection>
          </DetailMetaCard>

          <PipelineDataCard text={detail.pipeline_data} />
          <VarsCard title="Pipeline vars" text={detail.pipeline_vars} />
          <VarsCard title="Secure vars" text={detail.pipeline_vars_secure} />
          {hasRetryVars ? <VarsCard title="Retry vars" text={detail.retry_vars} /> : null}
        </div>
      ) : null}

      {subview === "logs" ? (
        <div className="pde-panel">
          {logStatus === "loading" || logStatus === "idle" ? <p className="pde-muted">Loading logs...</p> : null}
          {logStatus === "not_ready" ? (
            <p className="pde-muted">Logs not ready yet — the Job may still be running or has not uploaded artifacts.</p>
          ) : null}
          {logStatus === "error" ? <p className="pde-error">{logError}</p> : null}
          {logStatus === "ready" ? <LogConsole text={logText || ""} logStatus={logStatus} /> : null}
        </div>
      ) : null}

      {subview === "viewer" ? (
        <div className="pde-panel pde-panel-viewer">
          {props.reportStatus === "loading" || props.reportStatus === "idle" ? (
            <p className="pde-muted">Loading pipeline report...</p>
          ) : null}
          {props.reportStatus === "not_ready" ? (
            <p className="pde-muted">Report not ready yet — the Job may still be running or has not uploaded artifacts.</p>
          ) : null}
          {props.reportStatus === "error" ? <p className="pde-error">{props.reportError}</p> : null}
          {props.reportStatus === "ready" && props.report ? <PipelineViewer report={props.report} /> : null}
        </div>
      ) : null}

      {subview === "output" ? (
        <div className="pde-detail-sections">
          <div className="pde-output-actions">
            <Btn
              onClick={() => props.onDownload(String(detail.id), "output_files")}
              disabled={!props.output?.has_output_files}
              icon="download"
            >
              Download output artifacts
            </Btn>
          </div>
          {props.outputStatus === "loading" || props.outputStatus === "idle" ? (
            <p className="pde-muted">Loading run output...</p>
          ) : null}
          {props.outputStatus === "error" ? <p className="pde-error">{props.outputError}</p> : null}
          {props.outputStatus === "not_ready" || (props.outputStatus === "ready" && !hasOutput) ? (
            <p className="pde-muted">Run has no output artifacts (yet)</p>
          ) : null}
          {props.outputStatus === "ready" && hasOutput ? (
            <>
              <FoldCard title="Output params">
                <OutputYaml content={props.output?.params_yaml} />
              </FoldCard>
              <FoldCard title="Output params secure">
                <OutputYaml content={props.output?.params_secure_yaml} />
              </FoldCard>
            </>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

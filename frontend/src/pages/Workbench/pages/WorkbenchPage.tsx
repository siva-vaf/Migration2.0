import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import Button from "../../../components/ui/Button";
import { Alert, EmptyState, LoadingState } from "../../../components/ui/FeedbackStates";
import Icon, { type IconName } from "../../../components/ui/Icon";
import Modal from "../../../components/ui/Modal";
import StatusBadge from "../../../components/ui/StatusBadge";
import { environment } from "../../../config/environment";
import { useToast } from "../../../context/ToastContext";
import { commonRoot } from "../../../lib/fileTree";
import { usePolling } from "../../../lib/hooks/usePolling";
import { routePaths, type WorkbenchTab } from "../../../routes/routePaths";
import { useProjectsStore } from "../../../store/projectsStore";
import { classNames } from "../../../utils/classNames";
import { formatDateTime, shortId } from "../../../utils/formatters";
import { projectsApi, runsApi } from "../../Projects/api/projectsApi";
import type {
  FileChange,
  FileContent,
  FileDiff,
  Project,
  Run,
  RunEvent,
  RunSummary,
  SourceFile,
} from "../../Projects/types/projectTypes";
import ArchitecturePanel, { type ArchitectureView } from "../components/ArchitecturePanel";
import CodeViewer from "../components/CodeViewer";
import DiffViewer from "../components/DiffViewer";
import FileExplorer from "../components/FileExplorer";
import PipelinePanel from "../components/PipelinePanel";
import ResultsPanel from "../components/ResultsPanel";
import StartRunModal from "../components/StartRunModal";
import { isRunActive, isRunWorking, runBadge } from "../workbenchPresentation";

/** A paused run changes only when someone resumes or stops it: check now and then, not every few seconds. */
const PAUSED_POLL_MS = 30_000;

const TABS: { key: WorkbenchTab; label: string; icon: IconName }[] = [
  { key: "studio", label: "Studio", icon: "code" },
  { key: "architecture", label: "Architecture", icon: "layers" },
  { key: "pipeline", label: "Pipeline", icon: "pipeline" },
  { key: "diff", label: "Diff", icon: "diff" },
  { key: "results", label: "Results", icon: "beaker" },
];

type StudioView = "source" | "migrated";

export default function WorkbenchPage() {
  const { projectId = "" } = useParams();
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();
  const { showToast } = useToast();

  const [project, setProject] = useState<Project | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const lastEventId = useRef(0);
  const [startOpen, setStartOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);

  // Studio
  const [view, setView] = useState<StudioView>("source");
  const [sourceFiles, setSourceFiles] = useState<SourceFile[] | null>(null);
  const [runFiles, setRunFiles] = useState<FileChange[] | null>(null);
  const [selected, setSelected] = useState<Record<StudioView, string | null>>({ source: null, migrated: null });
  const [content, setContent] = useState<FileContent | null>(null);
  const [contentLoading, setContentLoading] = useState(false);
  // Diff
  const [diffPath, setDiffPath] = useState<string | null>(null);
  const [diff, setDiff] = useState<FileDiff | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const [diffScope, setDiffScope] = useState<"all" | "changed">("all");

  const runId = search.get("run") ?? runs[0]?.id ?? null;
  const active = isRunActive(run);
  const tab = (search.get("tab") as WorkbenchTab | null) ?? (active ? "pipeline" : "studio");

  const setParam = (key: "tab" | "run", value: string) =>
    setSearch(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set(key, value);
        return next;
      },
      { replace: key === "tab" }
    );

  // ---------------------------------------------------------------- project and runs
  const loadProject = useCallback(async () => {
    try {
      const [p, r] = await Promise.all([projectsApi.get(projectId), projectsApi.runs(projectId)]);
      setProject(p);
      setRuns(r);
    } catch (e) {
      setLoadError((e as Error).message);
    }
  }, [projectId]);

  useEffect(() => {
    setProject(null);
    setLoadError(null);
    setSourceFiles(null);
    setSelected({ source: null, migrated: null });
    loadProject();
    projectsApi
      .sourceFiles(projectId)
      .then(setSourceFiles)
      .catch(() => setSourceFiles([]));
  }, [projectId, loadProject]);

  // ---------------------------------------------------------------- selected run (+ live updates)
  useEffect(() => {
    setRun(null);
    setEvents([]);
    setRunFiles(null);
    setDiff(null);
    setDiffPath(null);
    lastEventId.current = 0;
    if (!runId) return;
    runsApi.get(runId).then(setRun).catch((e: Error) => showToast(e.message, "error"));
  }, [runId, showToast]);

  const pullEvents = useCallback(async (id: string) => {
    const fresh = await runsApi.events(id, lastEventId.current);
    if (fresh.length) {
      lastEventId.current = Math.max(lastEventId.current, fresh[fresh.length - 1].id);
      setEvents((all) => {
        const seen = new Set(all.map((e) => e.id));
        return [...all, ...fresh.filter((e) => !seen.has(e.id))];
      });
    }
    return fresh.length;
  }, []);

  usePolling(
    async () => {
      if (!runId) return;
      const r = await runsApi.get(runId);
      await pullEvents(runId);
      setRun(r);
      if (!isRunActive(r)) {
        loadProject();
        useProjectsStore.getState().refresh();
      }
    },
    !run || isRunWorking(run) ? environment.statusPollMs : PAUSED_POLL_MS,
    !!runId && (!run || active)
  );

  // Finished run: load every event (the poller may never have run) and the changed files.
  useEffect(() => {
    if (!run || active) return;
    (async () => {
      while ((await pullEvents(run.id)) >= 500) {
        /* page through long logs */
      }
    })().catch(() => undefined);
    runsApi
      .files(run.id)
      .then((files) => {
        setRunFiles(files);
        const firstChanged = files.find((f) => f.change !== "unchanged");
        setDiffPath((p) => p ?? firstChanged?.path ?? null);
      })
      .catch(() => setRunFiles([]));
  }, [run?.id, active, pullEvents]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---------------------------------------------------------------- studio file content
  const currentPath = selected[view];
  useEffect(() => {
    setContent(null);
    if (!currentPath) return;
    setContentLoading(true);
    const load: Promise<FileContent> =
      view === "source"
        ? projectsApi.sourceFile(projectId, currentPath)
        : runsApi.file(run!.id, currentPath).then((f) => ({
            path: f.path,
            text: f.target_text,
            is_binary: f.is_binary,
            truncated: false,
          }));
    load
      .then(setContent)
      .catch((e: Error) => setContent({ path: currentPath, text: `Could not load: ${e.message}`, is_binary: false, truncated: false }))
      .finally(() => setContentLoading(false));
  }, [view, currentPath, projectId, run?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---------------------------------------------------------------- diff content
  useEffect(() => {
    setDiff(null);
    if (!diffPath || !run || active) return;
    setDiffLoading(true);
    runsApi
      .file(run.id, diffPath)
      .then(setDiff)
      .catch((e: Error) => showToast(e.message, "error"))
      .finally(() => setDiffLoading(false));
  }, [diffPath, run?.id, active, showToast]); // eslint-disable-line react-hooks/exhaustive-deps

  const sourceItems = useMemo(() => (sourceFiles ?? []).map((f) => ({ path: f.path })), [sourceFiles]);
  const sourceRoot = useMemo(() => commonRoot(sourceItems.map((i) => i.path)), [sourceItems]);
  const migratedItems = useMemo(
    () => (runFiles ?? []).filter((f) => f.change !== "deleted").map((f) => ({ path: f.path, change: f.change })),
    [runFiles]
  );
  const changed = useMemo(() => (runFiles ?? []).filter((f) => f.change !== "unchanged"), [runFiles]);
  const diffItems = useMemo(() => (runFiles ?? []).map((f) => ({ path: f.path, change: f.change })), [runFiles]);

  const onStarted = (started: RunSummary) => {
    setStartOpen(false);
    showToast("Migration started", "success");
    setRuns((r) => [started, ...r]);
    setSearch({ run: started.id, tab: "pipeline" });
    useProjectsStore.getState().refresh();
  };

  const openInStudio = (target: ArchitectureView, path: string) => {
    setView(target);
    setSelected((s) => ({ ...s, [target]: path }));
    setParam("tab", "studio");
  };

  const deleteProject = async () => {
    try {
      await projectsApi.remove(projectId);
      useProjectsStore.getState().remove(projectId);
      showToast("Project deleted", "success");
      navigate(routePaths.dashboard);
    } catch (e) {
      showToast((e as Error).message, "error");
      setDeleteOpen(false);
    }
  };

  if (loadError) return <Alert title="Project not available">{loadError}</Alert>;
  if (!project) return <LoadingState label="Loading project…" />;

  const latestActive = runs.some((r) => isRunActive(r));
  const doc = project.assets.find((a) => a.kind === "technical_document");

  return (
    <div className="workbench">
      <div className="workbench-head">
        <div className="workbench-title">
          <h1>{project.name}</h1>
          <div className="stack-flow">
            <span className="muted">{project.migration_type}</span>
            {(project.source_stack || project.target_stack) && (
              <>
                <span className="stack-chip">{project.source_stack || "source"}</span>
                <Icon name="chevronRight" size={14} />
                <span className="stack-chip stack-chip-target">{project.target_stack || "target"}</span>
              </>
            )}
            {project.source_kind === "github" && project.source_repo && (
              <a
                className="source-repo small"
                href={`https://github.com/${project.source_repo}/tree/${project.source_commit ?? project.source_branch}`}
                target="_blank"
                rel="noreferrer"
                title={`Imported from GitHub at commit ${project.source_commit ?? ""}`}
              >
                <Icon name="github" size={13} /> {project.source_repo}
                <Icon name="gitBranch" size={12} /> {project.source_branch}
                {project.source_commit && <span className="mono muted">{project.source_commit.slice(0, 7)}</span>}
              </a>
            )}
          </div>
        </div>
        <div className="page-actions">
          {runs.length > 0 && (
            <label className="run-picker">
              <span className="muted small">Run</span>
              <select value={runId ?? ""} onChange={(e) => setParam("run", e.target.value)}>
                {runs.map((r, i) => (
                  <option key={r.id} value={r.id}>
                    #{runs.length - i} · {shortId(r.id)} · {runBadge(r).label} · {formatDateTime(r.created_at)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {run && <StatusBadge {...runBadge(run)} />}
          <Button variant="primary" icon="play" onClick={() => setStartOpen(true)} disabled={latestActive}>
            {runs.length ? "Run again" : "Start migration"}
          </Button>
          {run && !active && (
            <Button icon="download" onClick={() => runsApi.download(run.id).catch((e: Error) => showToast(e.message, "error"))}>
              Download
            </Button>
          )}
          <Button variant="ghost" icon="trash" onClick={() => setDeleteOpen(true)} title="Delete project" />
        </div>
      </div>

      <nav className="tabs" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            className={classNames("tab", tab === t.key && "on")}
            onClick={() => setParam("tab", t.key)}
          >
            <Icon name={t.icon} />
            {t.label}
            {t.key === "pipeline" && active && <span className="dot dot-info" />}
            {t.key === "diff" && changed.length > 0 && <span className="tab-count">{changed.length}</span>}
          </button>
        ))}
      </nav>

      {tab === "studio" && (
        <div className="split">
          <aside className="split-side">
            <div className="segmented segmented-block">
              <button className={classNames(view === "source" && "on")} onClick={() => setView("source")}>
                Original
              </button>
              <button
                className={classNames(view === "migrated" && "on")}
                onClick={() => setView("migrated")}
                disabled={!run || active || !runFiles?.length}
                title={!run ? "Run a migration first" : active ? "Available when the run finishes" : undefined}
              >
                Migrated
              </button>
            </div>
            {view === "source" ? (
              sourceFiles ? (
                <FileExplorer
                  items={sourceItems}
                  selected={selected.source}
                  onSelect={(p) => setSelected((s) => ({ ...s, source: p }))}
                  stripPrefix={sourceRoot}
                />
              ) : (
                <LoadingState />
              )
            ) : (
              <FileExplorer
                items={migratedItems}
                selected={selected.migrated}
                onSelect={(p) => setSelected((s) => ({ ...s, migrated: p }))}
              />
            )}
            <div className="split-side-foot small muted">
              {view === "source" ? `${sourceItems.length} files` : `${migratedItems.length} files`}
              {doc && view === "source" && (
                <button
                  className="link-button"
                  onClick={() => projectsApi.downloadAsset(projectId, "technical_document", doc.filename)}
                >
                  <Icon name="doc" size={13} /> {doc.filename}
                </button>
              )}
            </div>
          </aside>
          <section className="split-main">
            <CodeViewer
              path={currentPath}
              text={content?.text}
              isBinary={content?.is_binary}
              truncated={content?.truncated}
              loading={contentLoading}
              emptyLabel="Not available"
            />
          </section>
        </div>
      )}

      {tab === "architecture" && (
        <ArchitecturePanel projectId={projectId} runId={run && !active ? run.id : null} onOpenFile={openInStudio} />
      )}

      {tab === "pipeline" &&
        (run ? (
          <PipelinePanel run={run} events={events} projectName={project.name} onRunChange={setRun} />
        ) : runs.length ? (
          <LoadingState />
        ) : (
          <div className="card">
            <EmptyState title="No runs yet">
              <p className="muted">Start a migration to watch every agent step here, live.</p>
              <Button variant="primary" icon="play" onClick={() => setStartOpen(true)}>
                Start migration
              </Button>
            </EmptyState>
          </div>
        ))}

      {tab === "diff" &&
        (!run || active ? (
          <div className="card">
            <EmptyState title={run ? "The diff appears when the run finishes" : "No runs yet"} />
          </div>
        ) : (
          <div className="split">
            <aside className="split-side">
              <div className="segmented segmented-block" role="group" aria-label="Files to show">
                <button className={classNames(diffScope === "all" && "on")} aria-pressed={diffScope === "all"} onClick={() => setDiffScope("all")}>
                  All files
                </button>
                <button
                  className={classNames(diffScope === "changed" && "on")}
                  aria-pressed={diffScope === "changed"}
                  onClick={() => setDiffScope("changed")}
                >
                  Changed{runFiles ? ` (${changed.length})` : ""}
                </button>
              </div>
              {runFiles === null ? (
                <LoadingState />
              ) : diffScope === "all" ? (
                <FileExplorer items={diffItems} selected={diffPath} onSelect={setDiffPath} />
              ) : (
                <div className="changed-list">
                  {changed.length === 0 ? (
                    <p className="muted small changed-empty">No files changed.</p>
                  ) : (
                    changed.map((f) => (
                      <button
                        key={f.path}
                        className={classNames("changed-row", diffPath === f.path && "on")}
                        onClick={() => setDiffPath(f.path)}
                        title={f.path}
                      >
                        <span className={`tree-change tone-${f.change === "added" ? "ok" : f.change === "deleted" ? "bad" : "warn"}`}>
                          {f.change[0].toUpperCase()}
                        </span>
                        <span className="changed-path">{f.path}</span>
                        <span className="changed-stats small">
                          <span className="text-ok">+{f.additions}</span> <span className="text-bad">−{f.deletions}</span>
                        </span>
                      </button>
                    ))
                  )}
                </div>
              )}
              {runFiles && (
                <div className="split-side-foot small muted">
                  {runFiles.length} files · {changed.length} changed
                </div>
              )}
            </aside>
            <section className="split-main">
              <DiffViewer key={diffPath ?? ""} diff={diff} loading={diffLoading} />
            </section>
          </div>
        ))}

      {tab === "results" &&
        (run ? (
          <ResultsPanel
            run={run}
            projectName={project.name}
            runLabel={`Run #${runs.length - runs.findIndex((r) => r.id === run.id)} (${shortId(run.id)})`}
          />
        ) : (
          <div className="card">
            <EmptyState title="No results yet">Start a migration to get a verified report.</EmptyState>
          </div>
        ))}

      <StartRunModal open={startOpen} projectId={projectId} onClose={() => setStartOpen(false)} onStarted={onStarted} />
      <Modal
        open={deleteOpen}
        title="Delete project?"
        onClose={() => setDeleteOpen(false)}
        footer={
          <>
            <Button onClick={() => setDeleteOpen(false)}>Cancel</Button>
            <Button variant="danger" icon="trash" onClick={deleteProject}>
              Delete
            </Button>
          </>
        }
      >
        <p>
          <strong>{project.name}</strong>, its uploaded files and all {runs.length} run(s) with their reports will be
          removed permanently.
        </p>
      </Modal>
    </div>
  );
}

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  EmptyState,
  LoadingState,
} from "../../../components/ui/FeedbackStates";
import { classNames } from "../../../utils/classNames";
import { projectsApi, runsApi } from "../../Projects/api/projectsApi";
import type {
  ArchitectureGraph,
  ArchitectureNode,
} from "../../Projects/types/projectTypes";
import { layoutGraph, NODE_H, NODE_W } from "../architectureLayout";

export type ArchitectureView = "source" | "migrated";

const CHANGE_LABEL: Record<string, string> = {
  added: "New",
  modified: "Changed",
  unchanged: "Unchanged",
};

function splitLabel(label: string): { name: string; folder: string } {
  const trimmed = label.endsWith("/") ? label.slice(0, -1) : label;
  const i = trimmed.lastIndexOf("/");
  if (i < 0) return { name: label, folder: "" };
  return {
    name: trimmed.slice(i + 1) + (label.endsWith("/") ? "/" : ""),
    folder: trimmed.slice(0, i + 1),
  };
}

export default function ArchitecturePanel({
  projectId,
  runId,
  onOpenFile,
}: {
  projectId: string;
  /** A finished run, or null when there is no migrated code yet. */
  runId: string | null;
  onOpenFile: (view: ArchitectureView, path: string) => void;
}) {
  const [view, setView] = useState<ArchitectureView>(
    runId ? "migrated" : "source",
  );
  const [graphs, setGraphs] = useState<Record<string, ArchitectureGraph>>({});
  const [error, setError] = useState<string | null>(null);
  const [focus, setFocus] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [showTests, setShowTests] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const [available, setAvailable] = useState(0);

  useLayoutEffect(() => {
    const box = scroller.current;
    if (!box) return;
    const update = () => setAvailable(box.clientWidth);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(box);
    return () => observer.disconnect();
  });

  useEffect(() => {
    if (!runId && view === "migrated") setView("source");
  }, [runId, view]);

  const key = view === "migrated" ? `run:${runId}` : `project:${projectId}`;
  const graph = graphs[key];

  useEffect(() => {
    setFocus(null);
    setError(null);
    if (graphs[key]) return;
    const load =
      view === "migrated" && runId
        ? runsApi.architecture(runId)
        : projectsApi.architecture(projectId);
    let cancelled = false;
    load
      .then((g) => !cancelled && setGraphs((all) => ({ ...all, [key]: g })))
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  const testCount = graph?.nodes.filter((n) => n.layer === "tests").length ?? 0;
  const shown = useMemo(
    () => (graph?.nodes ?? []).filter((n) => showTests || n.layer !== "tests"),
    [graph, showTests],
  );
  const shownIds = useMemo(() => new Set(shown.map((n) => n.id)), [shown]);
  const edges = useMemo(
    () =>
      (graph?.edges ?? []).filter(
        (e) => shownIds.has(e.source) && shownIds.has(e.target),
      ),
    [graph, shownIds],
  );
  const layout = useMemo(
    () =>
      layoutGraph(
        shown.map((n) => n.id),
        edges,
      ),
    [shown, edges],
  );
  // Shrink wide diagrams to fit (not below 70 %), scroll beyond that.
  const scale = available
    ? Math.min(1, Math.max(0.7, available / layout.width))
    : 1;
  const nodeById = useMemo(() => new Map(shown.map((n) => [n.id, n])), [shown]);

  const links = useMemo(() => {
    const out = new Map<string, { imports: string[]; usedBy: string[] }>();
    for (const n of graph?.nodes ?? [])
      out.set(n.id, { imports: [], usedBy: [] });
    for (const e of graph?.edges ?? []) {
      out.get(e.source)?.imports.push(e.target);
      out.get(e.target)?.usedBy.push(e.source);
    }
    return out;
  }, [graph]);
  const labelOf = useMemo(
    () => new Map((graph?.nodes ?? []).map((n) => [n.id, n.label])),
    [graph],
  );

  const active = hover ?? focus;
  const related = useMemo(() => {
    if (!active) return null;
    const l = links.get(active);
    return new Set([active, ...(l?.imports ?? []), ...(l?.usedBy ?? [])]);
  }, [active, links]);

  const focused = focus ? graph?.nodes.find((n) => n.id === focus) : undefined;
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const n of graph?.nodes ?? [])
      if (n.change) c[n.change] = (c[n.change] ?? 0) + n.files;
    return c;
  }, [graph]);
  const layerCounts = useMemo(() => {
    const c = new Map<string, number>();
    for (const n of shown) c.set(n.layer, (c.get(n.layer) ?? 0) + 1);
    return c;
  }, [shown]);
  const layerLabel = useMemo(
    () => new Map((graph?.layers ?? []).map((l) => [l.key, l.label])),
    [graph],
  );

  const card = (n: ArchitectureNode, style?: React.CSSProperties) => {
    const { name, folder } = splitLabel(n.label);
    return (
      <button
        key={n.id}
        type="button"
        style={style}
        className={classNames(
          "arch-node",
          `arch-layer-${n.layer}`,
          focus === n.id && "on",
          related && !related.has(n.id) && "dim",
        )}
        aria-pressed={focus === n.id}
        onClick={() => setFocus((f) => (f === n.id ? null : n.id))}
        onMouseEnter={() => setHover(n.id)}
        onMouseLeave={() => setHover(null)}
        onFocus={() => setHover(n.id)}
        onBlur={() => setHover(null)}
        title={`${n.label} — ${layerLabel.get(n.layer) ?? n.layer}`}
      >
        <span className="arch-node-name">{name}</span>
        <span className="arch-node-folder">{folder || " "}</span>
        <span className="arch-node-meta">
          <span className="arch-node-layer">
            {layerLabel.get(n.layer) ?? n.layer}
          </span>
          {graph?.grouped && <span>{n.files} files</span>}
          {n.change && (
            <span className={`arch-badge arch-badge-${n.change}`}>
              {CHANGE_LABEL[n.change] ?? n.change}
            </span>
          )}
        </span>
      </button>
    );
  };

  const fileList = (ids: string[], empty: string) =>
    ids.length === 0 ? (
      <span className="muted small">{empty}</span>
    ) : (
      <ul className="arch-links">
        {ids.map((id) => (
          <li key={id}>
            <button
              type="button"
              className="link-button"
              onClick={() => setFocus(id)}
            >
              {labelOf.get(id) ?? id}
            </button>
          </li>
        ))}
      </ul>
    );

  const loose = layout.loose.map((id) => nodeById.get(id)!).filter(Boolean);

  return (
    <div className="arch">
      <div className="arch-toolbar">
        <div className="segmented" role="tablist" aria-label="Code version">
          <button
            role="tab"
            aria-selected={view === "source"}
            className={classNames(view === "source" && "on")}
            onClick={() => setView("source")}
          >
            Original
          </button>
          <button
            role="tab"
            aria-selected={view === "migrated"}
            className={classNames(view === "migrated" && "on")}
            onClick={() => setView("migrated")}
            disabled={!runId}
            title={runId ? undefined : "Available when a run has finished"}
          >
            Migrated
          </button>
        </div>
        {testCount > 0 && (
          <label className="arch-toggle small">
            <input
              type="checkbox"
              checked={showTests}
              onChange={(e) => setShowTests(e.target.checked)}
            />{" "}
            Show tests ({testCount})
          </label>
        )}
        {graph && (
          <span className="muted small">
            {graph.nodes.reduce((s, n) => s + n.files, 0)} code files ·{" "}
            {graph.edges.length} imports
            {view === "migrated" &&
              ` · ${counts.added ?? 0} new · ${counts.modified ?? 0} changed · ${counts.unchanged ?? 0} unchanged · ${graph.removed?.length ?? 0} removed`}
          </span>
        )}
      </div>

      {error && <Alert>{error}</Alert>}
      {!graph && !error && <LoadingState label="Reading the code…" />}
      {graph && graph.nodes.length === 0 && (
        <EmptyState title="No code files found">
          The diagram shows source files such as .py, .js, .ts and .java.
        </EmptyState>
      )}

      {graph && graph.nodes.length > 0 && (
        <>
          <div className="arch-legend small">
            {(graph.layers ?? [])
              .filter((l) => layerCounts.has(l.key))
              .map((l) => (
                <span
                  key={l.key}
                  className={`arch-legend-item arch-layer-${l.key}`}
                >
                  <i aria-hidden="true" />
                  {l.label}{" "}
                  <span className="muted">{layerCounts.get(l.key)}</span>
                </span>
              ))}
            <span className="arch-legend-item muted">
              <svg width="26" height="8" aria-hidden="true">
                <line x1="0" y1="4" x2="20" y2="4" />
                <path d="M20,0 L26,4 L20,8 z" />
              </svg>
              imports · left to right in call order · built from the code, no AI
            </span>
          </div>
          {graph.grouped && (
            <p className="muted small">
              This project is large, so each box is a folder. Lines show imports
              between folders.
            </p>
          )}

          <div className="arch-scroll" ref={scroller}>
            {layout.nodes.size > 0 && (
              <div
                className="arch-fit"
                style={{
                  width: layout.width * scale,
                  height: layout.height * scale,
                }}
              >
                <div
                  className="arch-canvas"
                  style={{
                    width: layout.width,
                    height: layout.height,
                    transform: scale < 1 ? `scale(${scale})` : undefined,
                  }}
                  onClick={(e) =>
                    e.target === e.currentTarget && setFocus(null)
                  }
                >
                  <svg
                    className="arch-lines"
                    width={layout.width}
                    height={layout.height}
                    aria-hidden="true"
                  >
                    <defs>
                      <marker
                        id="arch-arrow"
                        viewBox="0 0 8 8"
                        refX="7"
                        refY="4"
                        markerWidth="7"
                        markerHeight="7"
                        orient="auto-start-reverse"
                      >
                        <path d="M0,0 L8,4 L0,8 z" />
                      </marker>
                    </defs>
                    {layout.edges.map((l) => (
                      <path
                        key={`${l.source}>${l.target}`}
                        d={l.d}
                        markerEnd="url(#arch-arrow)"
                        className={classNames(
                          active && (l.source === active || l.target === active)
                            ? "on"
                            : active
                              ? "dim"
                              : undefined,
                        )}
                      />
                    ))}
                  </svg>
                  {[...layout.nodes.values()].map((p) =>
                    card(nodeById.get(p.id)!, {
                      position: "absolute",
                      left: p.x,
                      top: p.y,
                      width: NODE_W,
                      height: NODE_H,
                    }),
                  )}
                </div>
              </div>
            )}
            {loose.length > 0 && (
              <section
                className="arch-loose"
                aria-label="Files without imports"
              >
                <h3>No imports to or from other files</h3>
                <div className="arch-loose-list">
                  {loose.map((n) => card(n, { width: NODE_W, height: NODE_H }))}
                </div>
              </section>
            )}
          </div>

          {focused ? (
            <div className="arch-detail">
              <div className="arch-detail-head">
                <strong className="mono">{focused.label}</strong>
                <span className="muted small">
                  {layerLabel.get(focused.layer)}
                </span>
                {!graph.grouped && (
                  <button
                    type="button"
                    className="link-button"
                    onClick={() => onOpenFile(view, focused.id)}
                  >
                    Open in Studio
                  </button>
                )}
              </div>
              <div className="arch-detail-grid">
                <div>
                  <span className="mini-stat-label">Imports</span>
                  {fileList(
                    links.get(focused.id)?.imports ?? [],
                    "Nothing from this project",
                  )}
                </div>
                <div>
                  <span className="mini-stat-label">Used by</span>
                  {fileList(
                    links.get(focused.id)?.usedBy ?? [],
                    "Not imported by any file",
                  )}
                </div>
              </div>
            </div>
          ) : (
            <p className="muted small">
              Select a box to see what it imports and what uses it.
            </p>
          )}

          {view === "migrated" && (graph.removed?.length ?? 0) > 0 && (
            <p className="muted small">
              Removed in the migration:{" "}
              <span className="mono">{graph.removed!.join(", ")}</span>
            </p>
          )}
        </>
      )}
    </div>
  );
}

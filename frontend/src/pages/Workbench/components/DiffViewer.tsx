import { useMemo, useState } from "react";
import { EmptyState, LoadingState } from "../../../components/ui/FeedbackStates";
import { diffLines, foldUnchanged, sideBySide, splitLines, type SideCell, type SideRow } from "../../../lib/lineDiff";
import { highlightLines } from "../../../lib/syntaxHighlight";
import { useEditorPreferencesStore } from "../../../store/editorPreferencesStore";
import { classNames } from "../../../utils/classNames";
import type { FileDiff } from "../../Projects/types/projectTypes";
import { languageOf } from "../workbenchPresentation";

function Cell({ cell, side, kind, html }: { cell?: SideCell; side: "l" | "r"; kind: string; html: string[] }) {
  const tone =
    !cell ? "diff-empty" : kind === "equal" ? "" : side === "l" ? "diff-del" : "diff-add";
  return (
    <>
      <td className={classNames("code-no", tone)}>{cell?.no ?? ""}</td>
      <td className={classNames("code-line", tone)}>
        {cell && kind !== "equal" && <span className="diff-sign">{side === "l" ? "−" : "+"}</span>}
        {/* highlight.js escapes the source, so this HTML only contains its own <span> tags */}
        <span dangerouslySetInnerHTML={{ __html: (cell && html[cell.no - 1]) || " " }} />
      </td>
    </>
  );
}

export default function DiffViewer({ diff, loading }: { diff: FileDiff | null; loading?: boolean }) {
  const { fontSize, wordWrap } = useEditorPreferencesStore();
  const [expanded, setExpanded] = useState<Set<number>>(new Set());

  const leftHtml = useMemo(() => (diff ? highlightLines(diff.source_text ?? "", diff.path) : []), [diff]);
  const rightHtml = useMemo(() => (diff ? highlightLines(diff.target_text ?? "", diff.path) : []), [diff]);

  const rows = useMemo<SideRow[]>(() => {
    if (!diff) return [];
    const all = sideBySide(diffLines(splitLines(diff.source_text), splitLines(diff.target_text)));
    return foldUnchanged(all).flatMap((row) =>
      row.kind === "skip" && expanded.has(row.from) ? all.slice(row.from, row.from + row.count) : [row]
    );
  }, [diff, expanded]);

  if (loading) return <LoadingState />;
  if (!diff) return <EmptyState title="Select a changed file">Pick a file on the left to compare both versions.</EmptyState>;
  if (diff.is_binary) return <EmptyState title="Binary file">Binary files cannot be compared as text.</EmptyState>;
  if (diff.source_text === null && diff.target_text === null)
    return <EmptyState title="Too large to compare">Download the result to inspect this file.</EmptyState>;

  return (
    <div className="viewer">
      <div className="viewer-head">
        <span className="viewer-path mono">{diff.path}</span>
        <span className="viewer-lang">{languageOf(diff.path)}</span>
        <span className="diff-stats">
          <span className="text-ok">+{diff.additions}</span> <span className="text-bad">−{diff.deletions}</span>
        </span>
      </div>
      <div className="diff-columns-head">
        <span>Original</span>
        <span>Migrated</span>
      </div>
      <div className="viewer-body">
        <div className={classNames("code code-syntax diff", wordWrap && "code-wrap")} style={{ fontSize }}>
          <table>
            <colgroup>
              <col className="col-no" />
              <col />
              <col className="col-no" />
              <col />
            </colgroup>
            <tbody>
              {rows.map((row, i) =>
                row.kind === "skip" ? (
                  <tr key={`s${row.from}`} className="diff-skip">
                    <td colSpan={4}>
                      <button onClick={() => setExpanded((s) => new Set(s).add(row.from))}>
                        ⋯ {row.count} unchanged line{row.count === 1 ? "" : "s"} — show
                      </button>
                    </td>
                  </tr>
                ) : (
                  <tr key={i}>
                    <Cell cell={row.left} side="l" kind={row.kind} html={leftHtml} />
                    <Cell cell={row.right} side="r" kind={row.kind} html={rightHtml} />
                  </tr>
                )
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

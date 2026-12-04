import type { ReactNode } from "react";
import { EmptyState, LoadingState } from "../../../components/ui/FeedbackStates";
import { splitLines } from "../../../lib/lineDiff";
import { useEditorPreferencesStore } from "../../../store/editorPreferencesStore";
import { classNames } from "../../../utils/classNames";
import { languageOf } from "../workbenchPresentation";

interface Props {
  path: string | null;
  text: string | null | undefined;
  loading?: boolean;
  isBinary?: boolean;
  truncated?: boolean;
  actions?: ReactNode;
  emptyLabel?: string;
}

export default function CodeViewer({ path, text, loading, isBinary, truncated, actions, emptyLabel }: Props) {
  const { fontSize, wordWrap } = useEditorPreferencesStore();

  let body: ReactNode;
  if (!path) body = <EmptyState title="Select a file">Choose a file in the explorer to view it.</EmptyState>;
  else if (loading) body = <LoadingState />;
  else if (isBinary) body = <EmptyState title="Binary file">This file cannot be shown as text.</EmptyState>;
  else if (text === null || text === undefined)
    body = <EmptyState title={emptyLabel ?? "Not available"}>This file has no text version here.</EmptyState>;
  else {
    const lines = splitLines(text);
    body = (
      <div className={classNames("code", wordWrap && "code-wrap")} style={{ fontSize }}>
        <table>
          <tbody>
            {lines.map((line, i) => (
              <tr key={i}>
                <td className="code-no">{i + 1}</td>
                <td className="code-line">{line || " "}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {truncated && <div className="code-note">Only the first 512 KB are shown.</div>}
      </div>
    );
  }

  return (
    <div className="viewer">
      <div className="viewer-head">
        <span className="viewer-path mono">{path ?? "No file selected"}</span>
        {path && <span className="viewer-lang">{languageOf(path)}</span>}
        <div className="viewer-actions">{actions}</div>
      </div>
      <div className="viewer-body">{body}</div>
    </div>
  );
}

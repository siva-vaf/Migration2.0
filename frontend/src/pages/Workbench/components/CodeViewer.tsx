import { useMemo, type ReactNode } from "react";
import { EmptyState, LoadingState } from "../../../components/ui/FeedbackStates";
import { highlightLines } from "../../../lib/syntaxHighlight";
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
  const lines = useMemo(() => (path && text ? highlightLines(text, path) : []), [path, text]);

  let body: ReactNode;
  if (!path) body = <EmptyState title="Select a file">Choose a file in the explorer to view it.</EmptyState>;
  else if (loading) body = <LoadingState />;
  else if (isBinary) body = <EmptyState title="Binary file">This file cannot be shown as text.</EmptyState>;
  else if (text === null || text === undefined)
    body = <EmptyState title={emptyLabel ?? "Not available"}>This file has no text version here.</EmptyState>;
  else {
    body = (
      <div className={classNames("code code-syntax", wordWrap && "code-wrap")} style={{ fontSize }}>
        <table>
          <tbody>
            {lines.map((line, i) => (
              <tr key={i}>
                <td className="code-no">{i + 1}</td>
                {/* highlight.js escapes the source, so this HTML only contains its own <span> tags */}
                <td className="code-line" dangerouslySetInnerHTML={{ __html: line || " " }} />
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

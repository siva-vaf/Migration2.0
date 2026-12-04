import Card from "../../../components/ui/Card";
import Icon from "../../../components/ui/Icon";
import type { FixSuggestion } from "../../Migrations/types/migrationTypes";
import { MarkdownDoc } from "./ReportDocument";

const SEVERITY_LABEL: Record<FixSuggestion["severity"], string> = {
  high: "High priority",
  medium: "Medium priority",
  low: "Low priority",
};

/** Problems found in the run and the steps to solve each one. */
export function FixSuggestionList({ suggestions }: { suggestions: FixSuggestion[] }) {
  if (suggestions.length === 0)
    return (
      <p className="fix-none">
        <Icon name="check" /> No problems were found that need action.
      </p>
    );
  return (
    <ol className="fix-list">
      {suggestions.map((s, i) => (
        <li key={i} className={`fix-item fix-${s.severity}`}>
          <div className="fix-head">
            <span className="fix-num">{i + 1}</span>
            <strong>{s.title}</strong>
            <span className={`fix-sev fix-sev-${s.severity}`}>{SEVERITY_LABEL[s.severity]}</span>
          </div>
          {s.problem && (
            <div className="fix-problem">
              <span className="fix-label">Problem</span>
              <MarkdownDoc text={s.problem} />
            </div>
          )}
          {s.files.length > 0 && (
            <div className="fix-files">
              <span className="fix-label">Files</span>
              {s.files.map((f) => (
                <code key={f}>{f}</code>
              ))}
            </div>
          )}
          <div className="fix-steps">
            <span className="fix-label">How to fix</span>
            <ol>
              {s.steps.map((step, n) => (
                <li key={n}>
                  <MarkdownDoc text={step} />
                </li>
              ))}
            </ol>
          </div>
        </li>
      ))}
    </ol>
  );
}

export default function FixSuggestions({ suggestions }: { suggestions: FixSuggestion[] | undefined }) {
  if (!suggestions) return null; // reports written before suggestions existed
  return (
    <Card title={suggestions.length ? `How to fix (${suggestions.length})` : "How to fix"}>
      <FixSuggestionList suggestions={suggestions} />
    </Card>
  );
}

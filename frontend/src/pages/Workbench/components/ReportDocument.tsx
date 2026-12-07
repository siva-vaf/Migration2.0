// Readable rendering of the run's report files: Markdown as formatted text with real tables,
// the patch as coloured diff lines, JSON pretty-printed. react-markdown never renders raw HTML
// from the document, so model-written text cannot inject markup.
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { classNames } from "../../../utils/classNames";

export const DOC_LABELS: Record<string, string> = {
  "migration_report.md": "Summary",
  "unresolved_issues.md": "Issues & how to fix",
  "manual_testing_guide.md": "Manual testing guide",
  "test_report.md": "Test report",
  "architecture_comparison.md": "Architecture",
  "dependency_changes.md": "Dependencies",
  "diff.patch": "Code changes",
  "test_report.json": "Test data (JSON)",
};

/** Tab order: what a reader needs first. JSON stays downloadable but is not a reading tab. */
export const DOC_ORDER = [
  "migration_report.md",
  "manual_testing_guide.md",
  "unresolved_issues.md",
  "test_report.md",
  "architecture_comparison.md",
  "dependency_changes.md",
  "diff.patch",
];

export const docLabel = (name: string) => DOC_LABELS[name] ?? name;

export function MarkdownDoc({ text }: { text: string }) {
  return (
    <div className="md-doc">
      <Markdown
        remarkPlugins={[remarkGfm]}
        components={{
          table: ({ children }) => (
            <div className="md-table-wrap">
              <table>{children}</table>
            </div>
          ),
          a: ({ children, href }) => (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {children}
            </a>
          ),
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}

function PatchDoc({ text }: { text: string }) {
  if (!text.trim()) return <p className="muted">No code changes.</p>;
  return (
    <pre className="patch-doc">
      {text.split("\n").map((line, i) => (
        <div
          key={i}
          className={classNames(
            line.startsWith("+++") || line.startsWith("---") || line.startsWith("diff ")
              ? "patch-file"
              : line.startsWith("@@")
                ? "patch-hunk"
                : line.startsWith("+")
                  ? "patch-add"
                  : line.startsWith("-") && "patch-del"
          )}
        >
          {line || " "}
        </div>
      ))}
    </pre>
  );
}

function JsonDoc({ text }: { text: string }) {
  let pretty = text;
  try {
    pretty = JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    /* show as is */
  }
  return <pre className="doc-view">{pretty}</pre>;
}

export default function ReportDocument({ name, text }: { name: string; text: string }) {
  if (name.endsWith(".md")) return <MarkdownDoc text={text} />;
  if (name.endsWith(".patch") || name.endsWith(".diff")) return <PatchDoc text={text} />;
  if (name.endsWith(".json")) return <JsonDoc text={text} />;
  return <pre className="doc-view">{text}</pre>;
}

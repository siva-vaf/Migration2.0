// One self-contained, readable HTML file with every report of a run: open it in any browser,
// share it, or print it to PDF. Rendered with the same components as the Results tab.
import type { TestReport } from "../Migrations/types/migrationTypes";
import { FixSuggestionList } from "./components/FixSuggestions";
import ReportDocument, { docLabel } from "./components/ReportDocument";

const STATUS_TEXT: Record<string, string> = {
  PASSED: "Passed",
  PARTIALLY_VERIFIED: "Partially verified",
  FAILED: "Failed",
};

const CSS = `
*{box-sizing:border-box}
body{margin:0;font:15px/1.6 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#1f1a17;background:#fff}
main{max-width:980px;margin:0 auto;padding:40px 32px 64px}
h1{font-size:28px;margin:0 0 4px}
h2{font-size:20px;margin:28px 0 10px;padding-bottom:6px;border-bottom:1px solid #e8e1da}
h3{font-size:16px;margin:20px 0 8px}
.meta{color:#6f655d;margin:0 0 20px}
.missing-tools{background:#fff4e0;border:1px solid #f0c27a;color:#7a4b00;border-radius:8px;padding:12px 14px}
.status{display:inline-block;padding:2px 12px;border-radius:999px;font-weight:700;font-size:13px}
.status-PASSED{background:#e6f6ec;color:#15803d}.status-PARTIALLY_VERIFIED{background:#fdf4d8;color:#a16207}.status-FAILED{background:#fdeaea;color:#c0262d}
section.doc{margin-top:36px;page-break-before:always}
section.doc>h2.doc-title{font-size:24px;color:#4f46e5;border-bottom:2px solid #6366f1}
code{font-family:ui-monospace,Consolas,monospace;font-size:.9em;background:#f5f1ed;padding:1px 5px;border-radius:4px}
pre{font-family:ui-monospace,Consolas,monospace;font-size:12.5px;background:#f5f1ed;padding:12px;border-radius:8px;overflow:auto;white-space:pre-wrap}
pre code{background:none;padding:0}
.md-table-wrap{overflow:auto;margin:10px 0}
table{border-collapse:collapse;width:100%;font-size:13.5px}
th,td{border:1px solid #e8e1da;padding:6px 10px;text-align:left;vertical-align:top}
th{background:#faf6f2}
.patch-add{background:#e3f7e8}.patch-del{background:#fde8e8}.patch-hunk{color:#1d63c7}.patch-file{font-weight:700}
.patch-doc div{white-space:pre-wrap}
.fix-list{list-style:none;padding:0;margin:0}
.fix-item{border:1px solid #e8e1da;border-left:4px solid #a16207;border-radius:8px;padding:12px 16px;margin:0 0 12px;page-break-inside:avoid}
.fix-high{border-left-color:#c0262d}.fix-low{border-left-color:#6f655d}
.fix-head{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.fix-num{font-weight:700;color:#6f655d}
.fix-sev{font-size:12px;padding:1px 8px;border-radius:999px;background:#f0ebe6}
.fix-label{display:block;font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:#6f655d;margin-top:8px}
.fix-steps ol{margin:4px 0 0;padding-left:22px}
.fix-steps p,.fix-problem p{margin:2px 0}
.fix-files code{margin-right:6px}
.fix-none{color:#15803d;font-weight:600}
.fix-none svg{display:none}
body{font-family:"Google Sans","Google Sans Variable",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
@media print{main{padding:0}section.doc{page-break-before:always}}
`;

export interface ExportInput {
  projectName: string;
  runLabel: string;
  report: TestReport;
  documents: { name: string; text: string }[];
}

export async function buildReportHtml({ projectName, runLabel, report, documents }: ExportInput): Promise<string> {
  const { renderToStaticMarkup } = await import("react-dom/server");
  const t = report.target.totals;
  const body = renderToStaticMarkup(
    <main>
      <h1>{projectName} — migration report</h1>
      <p className="meta">
        {runLabel} · {report.source_stack} → {report.target_stack}
        {report.finished_at && ` · finished ${new Date(report.finished_at).toLocaleString()}`}
      </p>
      <p>
        <span className={`status status-${report.overall_status}`}>{STATUS_TEXT[report.overall_status] ?? report.overall_status}</span>{" "}
        Build {report.target.build_ok ? "succeeded" : "failed"} · {t.passed} of {t.total} tests passed
      </p>
      {report.missing_tools && report.missing_tools.length > 0 && (
        <p className="missing-tools">
          <strong>
            {report.missing_tools.join(", ")} {report.missing_tools.length > 1 ? "are" : "is"} not available on the server.
            Download the code to your machine and test it manually.
          </strong>
        </p>
      )}
      {report.fix_suggestions && (
        <>
          <h2>How to fix</h2>
          <FixSuggestionList suggestions={report.fix_suggestions} />
        </>
      )}
      {documents.map((d) => (
        <section key={d.name} className="doc">
          <h2 className="doc-title">{docLabel(d.name)}</h2>
          <ReportDocument name={d.name} text={d.text} />
        </section>
      ))}
    </main>
  );
  const title = `${projectName} — migration report`.replace(/[<>&"]/g, "");
  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title}</title><style>${CSS}</style></head><body>${body}</body></html>`;
}

export function saveFile(fileName: string, content: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Prints the HTML through a hidden frame, so the browser's "Save as PDF" can be used. No pop-up needed. */
export function printHtml(html: string) {
  const frame = document.createElement("iframe");
  frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
  frame.srcdoc = html;
  frame.onload = () => {
    frame.contentWindow?.focus();
    frame.contentWindow?.print();
    setTimeout(() => frame.remove(), 60_000);
  };
  document.body.appendChild(frame);
}

export const safeFileName = (text: string) => text.replace(/[^\w.-]+/g, "_").replace(/^_+|_+$/g, "") || "report";

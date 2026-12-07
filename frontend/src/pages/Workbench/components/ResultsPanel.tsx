import { useEffect, useState } from "react";
import Button from "../../../components/ui/Button";
import Card from "../../../components/ui/Card";
import { Alert, EmptyState, LoadingState } from "../../../components/ui/FeedbackStates";
import { useToast } from "../../../context/ToastContext";
import { classNames } from "../../../utils/classNames";
import ReportSummary from "../../Migrations/components/ReportSummary";
import { runsApi } from "../../Projects/api/projectsApi";
import type { Run, RunReport } from "../../Projects/types/projectTypes";
import { buildReportHtml, printHtml, safeFileName, saveFile } from "../reportExport";
import { isRunActive } from "../workbenchPresentation";
import FixSuggestions from "./FixSuggestions";
import MissingToolsNotice, { MANUAL_GUIDE } from "./MissingToolsNotice";
import ReportDocument, { DOC_ORDER, docLabel } from "./ReportDocument";

const MIME: Record<string, string> = {
  md: "text/markdown;charset=utf-8",
  json: "application/json;charset=utf-8",
  patch: "text/x-diff;charset=utf-8",
};

export default function ResultsPanel({ run, projectName, runLabel }: { run: Run; projectName: string; runLabel: string }) {
  const { showToast } = useToast();
  const [report, setReport] = useState<RunReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [docName, setDocName] = useState<string | null>(null);
  const [docs, setDocs] = useState<Record<string, string>>({});
  const [exporting, setExporting] = useState(false);
  const active = isRunActive(run);

  const readable = report ? DOC_ORDER.filter((n) => report.documents.includes(n)) : [];
  const others = report ? report.documents.filter((n) => !DOC_ORDER.includes(n) && !n.endsWith(".json")) : [];
  const tabs = [...readable, ...others];

  useEffect(() => {
    if (active) return;
    setReport(null);
    setError(null);
    setDocs({});
    runsApi
      .report(run.id)
      .then((r) => {
        setReport(r);
        const failed = r.test_report.overall_status !== "PASSED" && r.documents.includes("unresolved_issues.md");
        setDocName(
          r.documents.includes(MANUAL_GUIDE)
            ? MANUAL_GUIDE
            : failed
              ? "unresolved_issues.md"
              : r.documents.includes("migration_report.md")
                ? "migration_report.md"
                : (r.documents[0] ?? null),
        );
      })
      .catch((e: Error) => setError(e.message));
  }, [run.id, active]);

  const loadDoc = async (name: string): Promise<string> => {
    if (docs[name] !== undefined) return docs[name];
    const text = await runsApi.document(run.id, name);
    setDocs((d) => ({ ...d, [name]: text }));
    return text;
  };

  useEffect(() => {
    if (docName) loadDoc(docName).catch((e: Error) => setDocs((d) => ({ ...d, [docName]: `Could not load: ${e.message}` })));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run.id, docName]);

  const downloadProject = () => runsApi.download(run.id).catch((e: Error) => showToast(e.message, "error"));

  const downloadCurrent = () => {
    if (!docName || docs[docName] === undefined) return;
    const ext = docName.split(".").pop() ?? "txt";
    saveFile(`${safeFileName(projectName)}_${docName}`, docs[docName], MIME[ext] ?? "text/plain;charset=utf-8");
  };

  const fullReport = async () => {
    if (!report) return null;
    const texts = await Promise.all(readable.map(async (name) => ({ name, text: await loadDoc(name) })));
    return buildReportHtml({ projectName, runLabel, report: report.test_report, documents: texts });
  };

  const exportAll = async (mode: "html" | "print") => {
    setExporting(true);
    try {
      const html = await fullReport();
      if (!html) return;
      if (mode === "html") saveFile(`${safeFileName(projectName)}_migration_report.html`, html, "text/html;charset=utf-8");
      else printHtml(html);
    } catch (e) {
      showToast((e as Error).message, "error");
    } finally {
      setExporting(false);
    }
  };

  if (active) {
    return <EmptyState title="Results appear when the run finishes">Follow the progress in the Pipeline tab.</EmptyState>;
  }
  if (error) return <Alert>{error}</Alert>;
  if (!report) return <LoadingState label="Loading report…" />;

  return (
    <div className="results">
      <MissingToolsNotice
        tools={report.test_report.missing_tools}
        runId={run.id}
        projectName={projectName}
        hasGuide={report.documents.includes(MANUAL_GUIDE)}
        onDownload={downloadProject}
      />

      <Card
        title="Result"
        actions={
          <>
            <Button icon="doc" disabled={exporting} onClick={() => exportAll("html")}>
              Download report
            </Button>
            <Button icon="download" disabled={exporting} onClick={() => exportAll("print")}>
              Save as PDF
            </Button>
            <Button variant="primary" icon="download" onClick={downloadProject}>
              Download migrated project
            </Button>
          </>
        }
      >
        <p className="muted small">
          <strong>Download report</strong> saves every report below as one readable page (open it in any browser).{" "}
          <strong>Save as PDF</strong> opens the print dialog — choose “Save as PDF”. The project ZIP also contains all
          reports and the build and test logs.
        </p>
      </Card>

      <FixSuggestions suggestions={report.test_report.fix_suggestions} />

      <ReportSummary report={report.test_report} />

      {tabs.length > 0 && (
        <Card
          title="Reports"
          actions={
            docName && (
              <Button icon="download" disabled={docs[docName] === undefined} onClick={downloadCurrent}>
                Download this report
              </Button>
            )
          }
        >
          <div className="doc-tabs" role="tablist">
            {tabs.map((name) => (
              <button
                key={name}
                role="tab"
                aria-selected={docName === name}
                className={classNames(docName === name && "on")}
                onClick={() => setDocName(name)}
              >
                {docLabel(name)}
              </button>
            ))}
          </div>
          {docName && docs[docName] !== undefined ? (
            <div className="doc-body">
              <ReportDocument name={docName} text={docs[docName]} />
            </div>
          ) : (
            <LoadingState label="Loading…" />
          )}
          {report.documents.includes("test_report.json") && (
            <p className="muted small doc-foot">
              Need the raw data?{" "}
              <button type="button" className="link-button" onClick={() => setDocName("test_report.json")}>
                Show test data (JSON)
              </button>
            </p>
          )}
        </Card>
      )}
    </div>
  );
}

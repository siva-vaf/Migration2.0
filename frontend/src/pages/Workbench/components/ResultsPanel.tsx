import { useEffect, useState } from "react";
import Button from "../../../components/ui/Button";
import Card from "../../../components/ui/Card";
import { Alert, EmptyState, LoadingState } from "../../../components/ui/FeedbackStates";
import { useToast } from "../../../context/ToastContext";
import { classNames } from "../../../utils/classNames";
import ReportSummary from "../../Migrations/components/ReportSummary";
import { runsApi } from "../../Projects/api/projectsApi";
import type { Run, RunReport } from "../../Projects/types/projectTypes";
import { isRunActive } from "../workbenchPresentation";

const DOC_LABELS: Record<string, string> = {
  "migration_report.md": "Migration report",
  "test_report.md": "Test report",
  "architecture_comparison.md": "Architecture",
  "dependency_changes.md": "Dependencies",
  "unresolved_issues.md": "Unresolved issues",
  "diff.patch": "Full diff (patch)",
  "test_report.json": "Test report (JSON)",
};

export default function ResultsPanel({ run }: { run: Run }) {
  const { showToast } = useToast();
  const [report, setReport] = useState<RunReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [docName, setDocName] = useState<string | null>(null);
  const [docText, setDocText] = useState<string | null>(null);
  const active = isRunActive(run);

  useEffect(() => {
    if (active) return;
    setReport(null);
    setError(null);
    runsApi
      .report(run.id)
      .then((r) => {
        setReport(r);
        setDocName(r.documents.includes("migration_report.md") ? "migration_report.md" : (r.documents[0] ?? null));
      })
      .catch((e: Error) => setError(e.message));
  }, [run.id, active]);

  useEffect(() => {
    if (!docName) return;
    setDocText(null);
    runsApi.document(run.id, docName).then(setDocText).catch((e: Error) => setDocText(`Could not load: ${e.message}`));
  }, [run.id, docName]);

  const download = () => runsApi.download(run.id).catch((e: Error) => showToast(e.message, "error"));

  if (active) {
    return <EmptyState title="Results appear when the run finishes">Follow the progress in the Pipeline tab.</EmptyState>;
  }
  if (error) return <Alert>{error}</Alert>;
  if (!report) return <LoadingState label="Loading report…" />;

  return (
    <div className="results">
      <Card
        title="Result"
        actions={
          <Button variant="primary" icon="download" onClick={download}>
            Download migrated project
          </Button>
        }
      >
        <p className="muted small">
          The ZIP contains the migrated project, every report below and the build and test logs.
        </p>
      </Card>

      <ReportSummary report={report.test_report} />

      {report.documents.length > 0 && (
        <Card title="Reports">
          <div className="doc-tabs" role="tablist">
            {report.documents.map((name) => (
              <button
                key={name}
                role="tab"
                aria-selected={docName === name}
                className={classNames(docName === name && "on")}
                onClick={() => setDocName(name)}
              >
                {DOC_LABELS[name] ?? name}
              </button>
            ))}
          </div>
          <pre className="doc-view">{docText ?? "Loading…"}</pre>
        </Card>
      )}
    </div>
  );
}

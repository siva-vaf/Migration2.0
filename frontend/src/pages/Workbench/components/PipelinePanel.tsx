import { useEffect, useState } from "react";
import Card from "../../../components/ui/Card";
import { Alert } from "../../../components/ui/FeedbackStates";
import { useToast } from "../../../context/ToastContext";
import { formatDateTime, formatNumber } from "../../../utils/formatters";
import JobProgressStepper from "../../Migrations/components/JobProgressStepper";
import { runsApi } from "../../Projects/api/projectsApi";
import type { Run, RunEvent } from "../../Projects/types/projectTypes";
import { summarizeError } from "../errorSummary";
import { isRunActive } from "../workbenchPresentation";
import AgentTeam from "./AgentTeam";
import MissingToolsNotice, { MANUAL_GUIDE } from "./MissingToolsNotice";
import PausedNotice from "./PausedNotice";

export default function PipelinePanel({
  run,
  events,
  projectName,
  onRunChange,
}: {
  run: Run;
  events: RunEvent[];
  projectName: string;
  onRunChange: (run: Run) => void;
}) {
  const active = isRunActive(run);
  const { showToast } = useToast();
  const [missingTools, setMissingTools] = useState<string[]>([]);
  const [hasGuide, setHasGuide] = useState(false);

  // A finished run's report says which tools were missing on the server.
  useEffect(() => {
    setMissingTools([]);
    setHasGuide(false);
    if (active) return;
    let cancelled = false;
    runsApi
      .report(run.id)
      .then((r) => {
        if (cancelled) return;
        setMissingTools(r.test_report.missing_tools ?? []);
        setHasGuide(r.documents.includes(MANUAL_GUIDE));
      })
      .catch(() => undefined); // no report yet (e.g. the run stopped early): nothing to show
    return () => {
      cancelled = true;
    };
  }, [run.id, active]);

  return (
    <div className="pipeline">
      <MissingToolsNotice
        tools={missingTools}
        runId={run.id}
        projectName={projectName}
        hasGuide={hasGuide}
        onDownload={() => runsApi.download(run.id).catch((e: Error) => showToast(e.message, "error"))}
      />

      {run.status === "paused" && <PausedNotice run={run} onChange={onRunChange} />}

      <Card>
        <JobProgressStepper phase={run.phase} progress={run.progress} />
      </Card>

      {run.errors.length > 0 && (
        <Alert title={active ? "Problems so far" : "Errors"}>
          <ul>
            {run.errors.map((e, i) => (
              <ErrorItem key={i} text={e} />
            ))}
          </ul>
        </Alert>
      )}

      <div className="grid-4">
        <div className="mini-stat">
          <span className="mini-stat-label">Model</span>
          <span className="mono">{run.primary_model}</span>
          {run.fallback_model && <span className="muted small">fallback {run.fallback_model}</span>}
        </div>
        <div className="mini-stat">
          <span className="mini-stat-label">Started</span>
          <span>{formatDateTime(run.started_at ?? run.created_at)}</span>
        </div>
        <div className="mini-stat">
          <span className="mini-stat-label">Finished</span>
          <span>{run.finished_at ? formatDateTime(run.finished_at) : run.status === "paused" ? "paused" : active ? "running…" : "–"}</span>
        </div>
        <div className="mini-stat">
          <span className="mini-stat-label">Tokens</span>
          <span>{formatNumber(run.token_usage?.total_tokens)}</span>
          <span className="muted small">{run.token_usage?.calls ?? 0} model calls</span>
        </div>
      </div>

      <AgentTeam run={run} events={events} />
    </div>
  );
}

/** One run error: a readable summary, with the full text (e.g. the provider's raw response) on request. */
function ErrorItem({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const { summary, hasDetails } = summarizeError(text);
  return (
    <li className="run-error">
      <span>{summary}</span>
      {hasDetails && (
        <>
          {" "}
          <button type="button" className="run-error-toggle" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            {open ? "Hide details" : "Show details"}
          </button>
          {open && <pre className="run-error-details">{text}</pre>}
        </>
      )}
    </li>
  );
}

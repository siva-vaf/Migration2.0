import { useEffect, useRef } from "react";
import Card from "../../../components/ui/Card";
import { Alert, EmptyState } from "../../../components/ui/FeedbackStates";
import { formatDateTime, formatNumber, formatTime } from "../../../utils/formatters";
import JobProgressStepper from "../../Migrations/components/JobProgressStepper";
import { humanize } from "../../Migrations/migrationPresentation";
import type { Run, RunEvent } from "../../Projects/types/projectTypes";
import { isRunActive } from "../workbenchPresentation";

export default function PipelinePanel({ run, events }: { run: Run; events: RunEvent[] }) {
  const logRef = useRef<HTMLDivElement>(null);
  const active = isRunActive(run);

  useEffect(() => {
    const el = logRef.current;
    if (el && active) el.scrollTop = el.scrollHeight; // follow the live log
  }, [events.length, active]);

  return (
    <div className="pipeline">
      <Card>
        <JobProgressStepper phase={run.phase} progress={run.progress} />
      </Card>

      {run.errors.length > 0 && (
        <Alert title={active ? "Problems so far" : "Errors"}>
          <ul>
            {run.errors.map((e, i) => (
              <li key={i}>{e}</li>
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
          <span>{run.finished_at ? formatDateTime(run.finished_at) : active ? "running…" : "–"}</span>
        </div>
        <div className="mini-stat">
          <span className="mini-stat-label">Tokens</span>
          <span>{formatNumber(run.token_usage?.total_tokens)}</span>
          <span className="muted small">{run.token_usage?.calls ?? 0} model calls</span>
        </div>
      </div>

      <Card title={`Agent activity (${events.length})`}>
        {events.length === 0 ? (
          <EmptyState title="Waiting for the first step">The run is queued and will start shortly.</EmptyState>
        ) : (
          <div className="event-log" ref={logRef}>
            {events.map((ev) => (
              <div key={ev.id} className={`event-row level-${ev.level}`}>
                <span className="event-time mono">{formatTime(ev.ts)}</span>
                <span className="event-phase">{humanize(ev.phase)}</span>
                <span className="event-msg">{ev.message}</span>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

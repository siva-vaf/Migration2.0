import Card, { CollapsibleCard } from "../../../components/ui/Card";
import StatusBadge from "../../../components/ui/StatusBadge";
import { overallStatusConfig } from "../../../config/phaseAndStatusConfig";
import { formatDateTime, formatNumber, truncate } from "../../../utils/formatters";
import { overallStatusBadge } from "../migrationPresentation";
import type { TestReport } from "../types/migrationTypes";
import CommandsTable from "./CommandsTable";
import IterationsTable from "./IterationsTable";
import PerTestTable from "./PerTestTable";
import RepairRounds from "./RepairRounds";
import TestTotalsCard from "./TestTotalsCard";

export default function ReportSummary({ report }: { report: TestReport }) {
  const verdict = overallStatusConfig[report.overall_status];
  const usage = report.token_usage;

  return (
    <>
      <Card className={`verdict verdict-${verdict?.tone ?? "neutral"}`}>
        <div className="verdict-head">
          <StatusBadge {...overallStatusBadge(report.overall_status)} />
          <span className="muted">{verdict?.description}</span>
        </div>
        <div className="verdict-meta">
          {report.source_stack || "source"} → {report.target_stack || "target"} · model <span className="mono">{report.model}</span>
          {report.fallback_model && (
            <>
              {" "}
              (fallback <span className="mono">{report.fallback_model}</span>
              {(report.models_used?.length ?? 0) > 1 ? ", used" : ", not needed"})
            </>
          )}
        </div>
        {report.status_reasons.length > 0 && (
          <ul className="reasons">
            {report.status_reasons.map((r, i) => (
              <li key={i} title={r}>
                {truncate(r, 400)}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <div className="grid-2">
        <TestTotalsCard
          title="Original project (baseline)"
          totals={report.baseline.totals}
          note={report.baseline.available ? "Tests ran on the original code." : `Not available: ${report.baseline.reason || "unknown"}`}
        />
        <TestTotalsCard
          title="Migrated project"
          totals={report.target.totals}
          note={report.target.build_ok ? "Build succeeded." : "Build failed."}
        />
      </div>

      <IterationsTable iterations={report.iterations} best={report.best_iteration} />
      <PerTestTable tests={report.per_test} />
      <RepairRounds rounds={report.repair_iterations} />
      <CommandsTable commands={report.commands_executed} rejected={report.rejected_commands} />

      {report.limitations.length > 0 && (
        <CollapsibleCard title={`Limitations (${report.limitations.length})`}>
          <ul className="small">
            {report.limitations.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>
        </CollapsibleCard>
      )}

      <p className="muted small footnote">
        Tokens used: {formatNumber(usage.total_tokens)} of {formatNumber(usage.budget)} · {usage.calls} model calls ·
        finished {formatDateTime(report.finished_at)}
      </p>
    </>
  );
}

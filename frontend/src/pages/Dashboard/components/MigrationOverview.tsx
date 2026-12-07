import { classNames } from "../../../utils/classNames";
import type { DashboardStats } from "../../Projects/types/projectTypes";

const METRICS: { key: keyof DashboardStats; label: string; tone?: "info" | "ok" | "warn" | "bad" }[] = [
  { key: "projects", label: "Projects" },
  { key: "runs", label: "Migration runs" },
  { key: "running", label: "In progress", tone: "info" },
  { key: "passed", label: "Passed", tone: "ok" },
  { key: "partially_verified", label: "Partially verified", tone: "warn" },
  { key: "failed", label: "Failed", tone: "bad" },
];

/** The dashboard stats from the API in one compact strip. `null` while loading. */
export default function MigrationOverview({ stats, failed }: { stats: DashboardStats | null; failed?: boolean }) {
  return (
    <section className="overview" aria-label="Migration overview" aria-busy={!stats && !failed}>
      {METRICS.map((m) => (
        <div key={m.key} className="overview-cell">
          {stats ? (
            <span className={classNames("overview-value", m.tone && stats[m.key] > 0 && `tone-${m.tone}`)}>{stats[m.key]}</span>
          ) : failed ? (
            <span className="overview-value overview-na" title="Could not load the statistics">
              –
            </span>
          ) : (
            <span className="skeleton skeleton-num" />
          )}
          <span className="overview-label">
            {m.tone && <span className={`dot dot-${m.tone}-static`} aria-hidden />}
            {m.label}
          </span>
        </div>
      ))}
    </section>
  );
}

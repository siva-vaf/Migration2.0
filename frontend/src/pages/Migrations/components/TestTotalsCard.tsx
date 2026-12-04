import Card from "../../../components/ui/Card";
import type { TestTotals } from "../types/migrationTypes";

export default function TestTotalsCard({ title, note, totals }: { title: string; note: string; totals: TestTotals }) {
  return (
    <Card title={title}>
      <div className="muted small">{note}</div>
      <div className="totals">
        <Stat label="Total" value={totals.total} />
        <Stat label="Passed" value={totals.passed} tone="ok" />
        <Stat label="Failed" value={totals.failed} tone={totals.failed ? "bad" : undefined} />
        <Stat label="Errors" value={totals.errors} tone={totals.errors ? "bad" : undefined} />
        <Stat label="Skipped" value={totals.skipped} />
      </div>
    </Card>
  );
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: "ok" | "bad" }) {
  return (
    <div className="stat">
      <div className={`stat-value ${tone ? `text-${tone}` : ""}`}>{value ?? 0}</div>
      <div className="stat-label">{label}</div>
    </div>
  );
}

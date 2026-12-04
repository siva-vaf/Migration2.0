import { CollapsibleCard } from "../../../components/ui/Card";
import type { RepairIterationRecord } from "../types/migrationTypes";

export default function RepairRounds({ rounds }: { rounds: RepairIterationRecord[] }) {
  if (rounds.length === 0) return null;
  return (
    <CollapsibleCard title={`Repair rounds (${rounds.length})`}>
      {rounds.map((r) => (
        <div key={r.iteration} className="repair-round">
          <div className="repair-round-title">
            Round {r.iteration} · {r.kind}
            {r.rolled_back && <span className="tag tag-bad">rolled back</span>}
          </div>
          <ItemList label="Files changed" items={r.files_changed} mono />
          <ItemList label="Failures addressed" items={r.failures_addressed} />
          <ItemList label="Rejected patches" items={r.rejected_patches} />
          <ItemList label="Notes" items={r.notes} />
        </div>
      ))}
    </CollapsibleCard>
  );
}

function ItemList({ label, items, mono }: { label: string; items: string[]; mono?: boolean }) {
  if (items.length === 0) return null;
  return (
    <div className="item-list">
      <div className="muted small">{label}</div>
      <ul className={mono ? "mono small" : "small"}>
        {items.map((x, i) => (
          <li key={i}>{x}</li>
        ))}
      </ul>
    </div>
  );
}

import { CollapsibleCard } from "../../../components/ui/Card";
import { formatTime } from "../../../utils/formatters";
import { humanize } from "../migrationPresentation";
import type { JobEvent } from "../types/migrationTypes";

export default function JobEventsLog({ events, defaultOpen }: { events: JobEvent[]; defaultOpen: boolean }) {
  return (
    <CollapsibleCard title={`Recent events (${events.length})`} defaultOpen={defaultOpen}>
      {events.length === 0 ? (
        <p className="muted">No events yet.</p>
      ) : (
        <table className="table events-table">
          <tbody>
            {[...events].reverse().map((ev, i) => (
              <tr key={`${ev.ts}-${i}`} className={`level-${ev.level}`}>
                <td className="mono nowrap">{formatTime(ev.ts)}</td>
                <td className="nowrap">{humanize(ev.phase)}</td>
                <td>{ev.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </CollapsibleCard>
  );
}

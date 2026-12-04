import { CollapsibleCard } from "../../../components/ui/Card";
import { formatDuration } from "../../../utils/formatters";
import { humanize } from "../migrationPresentation";
import type { CommandRecord, RejectedCommand } from "../types/migrationTypes";

export default function CommandsTable({ commands, rejected }: { commands: CommandRecord[]; rejected: RejectedCommand[] }) {
  if (commands.length === 0 && rejected.length === 0) return null;
  return (
    <CollapsibleCard title={`Commands executed (${commands.length})`}>
      <div className="table-scroll">
        <table className="table">
          <thead>
            <tr>
              <th>Phase</th>
              <th>Command</th>
              <th className="num">Exit</th>
              <th className="num">Time</th>
            </tr>
          </thead>
          <tbody>
            {commands.map((c, i) => (
              <tr key={i}>
                <td className="nowrap">{humanize(c.phase)}</td>
                <td className="mono small break">{c.cmd}</td>
                <td className={`num ${c.exit_code === 0 && !c.timed_out ? "text-ok" : "text-bad"}`}>
                  {c.timed_out ? "timeout" : (c.exit_code ?? "–")}
                </td>
                <td className="num nowrap">{formatDuration(c.duration_s)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rejected.length > 0 && (
        <>
          <h3>Rejected commands</h3>
          <ul className="mono small">
            {rejected.map((c, i) => (
              <li key={i}>
                {c.cmd} — {c.reason}
              </li>
            ))}
          </ul>
        </>
      )}
    </CollapsibleCard>
  );
}

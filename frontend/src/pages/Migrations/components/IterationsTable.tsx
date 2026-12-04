import Card from "../../../components/ui/Card";
import type { IterationRecord } from "../types/migrationTypes";

export default function IterationsTable({ iterations, best }: { iterations: IterationRecord[]; best: number | null }) {
  if (iterations.length === 0) return null;
  return (
    <Card title="Build & test iterations">
      <div className="table-scroll">
        <table className="table">
          <thead>
            <tr>
              <th>#</th>
              <th>Kind</th>
              <th>Build</th>
              <th>Static check</th>
              <th className="num">Passed</th>
              <th className="num">Failed</th>
              <th className="num">Errors</th>
              <th className="num">Total</th>
            </tr>
          </thead>
          <tbody>
            {iterations.map((it) => (
              <tr key={it.iteration} className={it.iteration === best ? "row-best" : ""}>
                <td>
                  {it.iteration}
                  {it.iteration === best && <span className="tag">kept</span>}
                </td>
                <td>{it.kind}</td>
                <td className={it.build_ok ? "text-ok" : "text-bad"}>{it.build_ok ? "OK" : "failed"}</td>
                <td className={it.static_ok ? "text-ok" : "text-bad"}>
                  {it.static_ok ? "OK" : `${it.static_issues} issue(s)`}
                </td>
                <td className="num">{it.passed}</td>
                <td className="num">{it.failed}</td>
                <td className="num">{it.errors}</td>
                <td className="num">{it.total}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

import { useMemo, useState } from "react";
import Card from "../../../components/ui/Card";
import StatusBadge from "../../../components/ui/StatusBadge";
import { classNames } from "../../../utils/classNames";
import { testOutcomeBadge } from "../migrationPresentation";
import type { PerTestEntry } from "../types/migrationTypes";

type Filter = "all" | "not_passing";

export default function PerTestTable({ tests }: { tests: PerTestEntry[] }) {
  const [filter, setFilter] = useState<Filter>("all");
  const notPassing = useMemo(() => tests.filter((t) => t.target_result !== "passed"), [tests]);
  const shown = filter === "all" ? tests : notPassing;
  if (tests.length === 0) return null;

  return (
    <Card
      title={`Tests (${tests.length})`}
      actions={
        <div className="segmented">
          <button className={classNames(filter === "all" && "on")} onClick={() => setFilter("all")}>
            All
          </button>
          <button className={classNames(filter === "not_passing" && "on")} onClick={() => setFilter("not_passing")}>
            Not passing ({notPassing.length})
          </button>
        </div>
      }
    >
      <div className="table-scroll">
        <table className="table">
          <thead>
            <tr>
              <th>Test</th>
              <th>Original</th>
              <th>Migrated</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((t) => (
              <tr key={t.name}>
                <td className="mono small break">
                  {t.name}
                  {t.generated && <span className="tag">generated</span>}
                </td>
                <td>
                  <StatusBadge small {...testOutcomeBadge(t.baseline_result)} />
                </td>
                <td>
                  <StatusBadge small {...testOutcomeBadge(t.target_result)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

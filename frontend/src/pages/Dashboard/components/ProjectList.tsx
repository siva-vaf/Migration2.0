import { Link, useNavigate } from "react-router-dom";
import Icon from "../../../components/ui/Icon";
import { workbenchPath } from "../../../routes/routePaths";
import { formatDateTime, formatRelative } from "../../../utils/formatters";
import type { Project } from "../../Projects/types/projectTypes";
import { isRunActive } from "../../Workbench/workbenchPresentation";
import ProjectStatus from "./ProjectStatus";
import StackFlow from "./StackFlow";

export default function ProjectList({ projects }: { projects: Project[] }) {
  const navigate = useNavigate();
  return (
    <div className="plist-wrap">
      <table className="plist">
        <thead>
          <tr>
            <th scope="col">Project</th>
            <th scope="col" className="col-stack">
              Source → target
            </th>
            <th scope="col" className="col-type">
              Migration
            </th>
            <th scope="col">Latest run</th>
            <th scope="col" className="col-runs">
              Runs
            </th>
            <th scope="col" className="col-updated">
              Updated
            </th>
            <th scope="col" className="col-actions">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {projects.map((p) => {
            const run = p.latest_run;
            const finished = run && !isRunActive(run);
            return (
              <tr key={p.id} onClick={() => navigate(workbenchPath(p.id))}>
                <td className="col-name">
                  <Link to={workbenchPath(p.id)} onClick={(e) => e.stopPropagation()}>
                    {p.name}
                  </Link>
                  {p.description && <span className="plist-desc">{p.description}</span>}
                </td>
                <td className="col-stack">
                  <StackFlow source={p.source_stack} target={p.target_stack} />
                </td>
                <td className="col-type">
                  <span className="plist-type">{p.migration_type}</span>
                </td>
                <td>
                  <ProjectStatus run={run} />
                </td>
                <td className="col-runs mono">{p.run_count}</td>
                <td className="col-updated" title={formatDateTime(p.updated_at)}>
                  {formatRelative(p.updated_at)}
                </td>
                <td className="col-actions" onClick={(e) => e.stopPropagation()}>
                  <span className="plist-actions">
                    {run && (
                      <Link to={workbenchPath(p.id, "pipeline", run.id)} className="icon-btn" title="Pipeline" aria-label={`Pipeline of ${p.name}`}>
                        <Icon name="pipeline" size={15} />
                      </Link>
                    )}
                    {finished && (
                      <Link to={workbenchPath(p.id, "results", run.id)} className="icon-btn" title="Results" aria-label={`Results of ${p.name}`}>
                        <Icon name="barChart" size={15} />
                      </Link>
                    )}
                    <Link to={workbenchPath(p.id)} className="icon-btn" title="Open" aria-label={`Open ${p.name}`}>
                      <Icon name="chevronRight" size={15} />
                    </Link>
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function ProjectListSkeleton() {
  return (
    <div className="plist-wrap" aria-busy>
      {[0, 1, 2].map((i) => (
        <div key={i} className="plist-skeleton-row">
          <span className="skeleton" style={{ width: "22%" }} />
          <span className="skeleton" style={{ width: "26%" }} />
          <span className="skeleton" style={{ width: "14%" }} />
          <span className="skeleton" style={{ width: "10%" }} />
        </div>
      ))}
    </div>
  );
}

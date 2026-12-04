import { Link } from "react-router-dom";
import Icon from "../../../components/ui/Icon";
import StatusBadge from "../../../components/ui/StatusBadge";
import { workbenchPath } from "../../../routes/routePaths";
import { formatDateTime } from "../../../utils/formatters";
import { humanize } from "../../Migrations/migrationPresentation";
import type { Project } from "../../Projects/types/projectTypes";
import { isRunActive, runBadge } from "../../Workbench/workbenchPresentation";

export default function ProjectCard({ project }: { project: Project }) {
  const run = project.latest_run;
  const active = isRunActive(run);
  return (
    <Link to={workbenchPath(project.id)} className="project-card">
      <div className="project-card-head">
        <span className="project-card-icon">
          <Icon name="layers" size={18} />
        </span>
        <div className="project-card-title">
          <strong>{project.name}</strong>
          <span className="muted small">{project.migration_type}</span>
        </div>
        {run ? <StatusBadge small {...runBadge(run)} /> : <StatusBadge small tone="neutral" label="Not run" />}
      </div>
      {project.description && <p className="project-card-desc muted">{project.description}</p>}
      <div className="stack-flow">
        <span className="stack-chip">{project.source_stack || "Source"}</span>
        <Icon name="chevronRight" size={14} />
        <span className="stack-chip stack-chip-target">{project.target_stack || "Target"}</span>
      </div>
      {active && run && (
        <div className="project-card-progress">
          <div className="progress-track">
            <div className="progress-bar" style={{ width: `${run.progress}%` }} />
          </div>
          <span className="small muted">
            {humanize(run.phase)} · {run.progress}%
          </span>
        </div>
      )}
      <div className="project-card-foot muted small">
        <span>
          {project.run_count} run{project.run_count === 1 ? "" : "s"}
        </span>
        <span>Updated {formatDateTime(project.updated_at)}</span>
      </div>
    </Link>
  );
}

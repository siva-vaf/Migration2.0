import { useMemo, useState, type MouseEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import Icon from "../../../components/ui/Icon";
import { workbenchPath } from "../../../routes/routePaths";
import type { Project } from "../../Projects/types/projectTypes";
import { KIND_LABEL, transformationOf } from "../stackModel";
import MigrationStatus from "./MigrationStatus";
import ProjectActions from "./ProjectActions";
import ProjectMetadata from "./ProjectMetadata";
import TechnologyStack from "./TechnologyStack";

/** Lines per stack before "Show more". */
const STACK_LIMIT = 3;

export default function MigrationProjectCard({ project }: { project: Project }) {
  const navigate = useNavigate();
  const t = useMemo(() => transformationOf(project), [project]);
  const [expanded, setExpanded] = useState(false);
  const hidden = Math.max(0, t.source.length - STACK_LIMIT) + Math.max(0, t.target.length - STACK_LIMIT);
  const open = workbenchPath(project.id);
  const stacksId = `stacks-${project.id}`;

  // The whole card opens the project; links, buttons and text selection keep their own behaviour.
  const onCardClick = (e: MouseEvent<HTMLElement>) => {
    if ((e.target as HTMLElement).closest("a, button, [role=menu]")) return;
    if (window.getSelection()?.toString()) return;
    navigate(open);
  };

  return (
    <article className="pcard" onClick={onCardClick} aria-labelledby={`pcard-title-${project.id}`}>
      <header className="pcard-head">
        <span className="pcard-icon" aria-hidden>
          <Icon name="folderCode" size={18} />
        </span>
        <div className="pcard-identity">
          <h3 className="pcard-title" id={`pcard-title-${project.id}`}>
            <Link to={open}>{project.name}</Link>
          </h3>
          {project.description && (
            <p className="pcard-desc" title={project.description}>
              {project.description}
            </p>
          )}
        </div>
        <div className="pcard-state">
          <MigrationStatus run={project.latest_run} />
          <ProjectActions project={project} />
        </div>
      </header>

      <div className="pcard-migration">
        <div className="pcard-kind">
          {t.kind && (
            <span className="pcard-kind-label">
              <Icon name={t.kind === "version_upgrade" ? "arrowUpCircle" : "gitBranch"} size={13} />
              {KIND_LABEL[t.kind]}
            </span>
          )}
          {project.migration_type && <span className="pcard-kind-text">{project.migration_type}</span>}
        </div>
        <div className="pcard-stacks" id={stacksId}>
          <TechnologyStack side="source" items={t.source} limit={expanded ? undefined : STACK_LIMIT} />
          <span className="pcard-arrow" aria-label="migrates to">
            <Icon name="arrowRight" size={16} />
          </span>
          <TechnologyStack side="target" items={t.target} limit={expanded ? undefined : STACK_LIMIT} />
        </div>
        {hidden > 0 && (
          <button type="button" className="pcard-more" aria-expanded={expanded} aria-controls={stacksId} onClick={() => setExpanded((x) => !x)}>
            <Icon name={expanded ? "chevronUp" : "chevronDown"} size={14} />
            {expanded ? "Show less" : `Show ${hidden} more`}
          </button>
        )}
      </div>

      <footer className="pcard-foot">
        <ProjectMetadata project={project} />
        <Link to={open} className="btn btn-sm pcard-open">
          Open project
          <Icon name="arrowRight" size={14} />
        </Link>
      </footer>
    </article>
  );
}

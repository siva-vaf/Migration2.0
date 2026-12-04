import type { Project } from "../../Projects/types/projectTypes";
import MigrationProjectCard from "./MigrationProjectCard";

export default function ProjectList({ projects }: { projects: Project[] }) {
  return (
    <ul className="pcards" aria-label="Projects">
      {projects.map((p) => (
        <li key={p.id}>
          <MigrationProjectCard project={p} />
        </li>
      ))}
    </ul>
  );
}

export function ProjectListSkeleton() {
  return (
    <ul className="pcards" aria-busy aria-label="Loading projects">
      {[0, 1].map((i) => (
        <li key={i} className="pcard pcard-skeleton">
          <div className="pcard-head">
            <span className="skeleton pcard-icon" />
            <div className="pcard-identity">
              <span className="skeleton" style={{ width: "32%", height: 14 }} />
              <span className="skeleton" style={{ width: "56%" }} />
            </div>
          </div>
          <div className="pcard-stacks">
            <span className="skeleton tstack" style={{ height: 72 }} />
            <span />
            <span className="skeleton tstack" style={{ height: 72 }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

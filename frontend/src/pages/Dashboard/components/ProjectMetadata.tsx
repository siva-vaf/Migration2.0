import Icon from "../../../components/ui/Icon";
import { formatDateTime, formatRelative } from "../../../utils/formatters";
import type { Project } from "../../Projects/types/projectTypes";

export default function ProjectMetadata({ project }: { project: Project }) {
  const runs = project.run_count;
  return (
    <ul className="pmeta">
      <li>
        <Icon name="play" size={13} />
        {runs === 0 ? "No runs yet" : `${runs} ${runs === 1 ? "run" : "runs"}`}
      </li>
      <li title={formatDateTime(project.updated_at)}>
        <Icon name="clock" size={13} />
        Updated {formatRelative(project.updated_at)}
      </li>
    </ul>
  );
}

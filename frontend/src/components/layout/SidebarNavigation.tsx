import { useEffect } from "react";
import { NavLink } from "react-router-dom";
import { brandAssets } from "../../config/brandAssets";
import { sidebarNavigation } from "../../config/sidebarNavigation";
import { runDotTone } from "../../pages/Workbench/workbenchPresentation";
import { workbenchPath } from "../../routes/routePaths";
import { useProjectsStore } from "../../store/projectsStore";
import { classNames } from "../../utils/classNames";
import Icon from "../ui/Icon";

const RECENT_COUNT = 8;

export default function SidebarNavigation() {
  const projects = useProjectsStore((s) => s.projects);
  const loaded = useProjectsStore((s) => s.loaded);
  const refresh = useProjectsStore((s) => s.refresh);

  useEffect(() => {
    if (!loaded) refresh();
  }, [loaded, refresh]);

  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-logo">
          <Icon name="migrate" size={18} />
        </span>
        <div>
          <div className="brand-name">{brandAssets.productName}</div>
          <div className="brand-tagline">{brandAssets.tagline}</div>
        </div>
      </div>

      <nav className="nav">
        {sidebarNavigation.map((link) => (
          <NavLink key={link.to} to={link.to} end className={({ isActive }) => classNames("nav-link", isActive && "active")}>
            <Icon name={link.icon} />
            {link.label}
          </NavLink>
        ))}
      </nav>

      <div className="sidebar-section">Recent projects</div>
      {projects.length === 0 ? (
        <div className="sidebar-empty">{loaded ? "No projects yet" : "Loading…"}</div>
      ) : (
        <nav className="nav">
          {projects.slice(0, RECENT_COUNT).map((project) => (
            <NavLink
              key={project.id}
              to={workbenchPath(project.id)}
              className={({ isActive }) => classNames("nav-job", isActive && "active")}
            >
              <span className={classNames("dot", `dot-${runDotTone(project.latest_run)}`)} />
              <span className="nav-job-text">
                <span className="nav-job-title">{project.name}</span>
                <span className="nav-job-id">{project.migration_type}</span>
              </span>
            </NavLink>
          ))}
        </nav>
      )}
    </aside>
  );
}

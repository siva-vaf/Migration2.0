import { Fragment } from "react";
import { Link, useLocation, useMatch } from "react-router-dom";
import { routePaths } from "../../routes/routePaths";
import { useProjectsStore } from "../../store/projectsStore";
import ThemeSwitch from "./ThemeSwitch";

interface Crumb {
  label: string;
  to?: string;
}

function useCrumbs(): Crumb[] {
  const { pathname } = useLocation();
  // The header sits outside the matched child route, so read the project id from the URL itself.
  const projectId = useMatch(routePaths.workbench)?.params.projectId;
  const project = useProjectsStore((s) => s.projects.find((p) => p.id === projectId));
  const projects = { label: "Projects", to: routePaths.dashboard };
  if (pathname === routePaths.newProject) return [projects, { label: "New project" }];
  if (pathname.startsWith(routePaths.settings)) return [{ label: "Settings" }];
  if (pathname.startsWith(routePaths.profile)) return [{ label: "Profile" }];
  if (projectId) return [projects, { label: project?.name ?? "Project" }];
  return [{ label: "Projects" }];
}

export default function WorkspaceHeader() {
  const crumbs = useCrumbs();
  return (
    <header className="ws-header">
      <nav className="ws-crumbs" aria-label="Breadcrumb">
        <ol>
          <li>
            <span className="ws-crumb-root">Workspace</span>
          </li>
          {crumbs.map((c, i) => (
            <Fragment key={i}>
              <li aria-hidden className="ws-crumb-sep">
                /
              </li>
              <li>
                {c.to && i < crumbs.length - 1 ? (
                  <Link to={c.to}>{c.label}</Link>
                ) : (
                  <span aria-current={i === crumbs.length - 1 ? "page" : undefined} className="ws-crumb-current">
                    {c.label}
                  </span>
                )}
              </li>
            </Fragment>
          ))}
        </ol>
      </nav>
      <div className="ws-header-actions">
        <ThemeSwitch saveToAccount />
      </div>
    </header>
  );
}

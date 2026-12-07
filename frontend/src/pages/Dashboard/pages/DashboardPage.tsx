import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import Button from "../../../components/ui/Button";
import Icon from "../../../components/ui/Icon";
import { environment } from "../../../config/environment";
import { usePolling } from "../../../lib/hooks/usePolling";
import { routePaths } from "../../../routes/routePaths";
import { useProjectsStore } from "../../../store/projectsStore";
import { projectsApi } from "../../Projects/api/projectsApi";
import type { DashboardStats } from "../../Projects/types/projectTypes";
import { isRunWorking } from "../../Workbench/workbenchPresentation";
import MigrationOverview from "../components/MigrationOverview";
import ProjectEmptyState from "../components/ProjectEmptyState";
import ProjectList, { ProjectListSkeleton } from "../components/ProjectList";

export default function DashboardPage() {
  const navigate = useNavigate();
  const { projects, loaded, error, refresh } = useProjectsStore();
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [statsFailed, setStatsFailed] = useState(false);
  const [query, setQuery] = useState("");
  const anyActive = projects.some((p) => isRunWorking(p.latest_run)); // paused runs need no polling

  usePolling(
    async () => {
      const [s] = await Promise.all([projectsApi.stats().catch(() => null), refresh()]);
      if (s) setStats(s);
      setStatsFailed(!s);
    },
    anyActive ? environment.statusPollMs : 30_000
  );

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return projects;
    return projects.filter((p) =>
      [p.name, p.migration_type, p.source_stack, p.target_stack, p.description].some((v) => v.toLowerCase().includes(q))
    );
  }, [projects, query]);

  const empty = loaded && !error && projects.length === 0;

  return (
    <div className="page-full dashboard">
      <header className="dash-head">
        <div>
          <h1>Projects</h1>
          <p>Manage, migrate and validate your application codebases.</p>
        </div>
        <Button variant="primary" icon="plus" onClick={() => navigate(routePaths.newProject)}>
          New project
        </Button>
      </header>

      <MigrationOverview stats={stats} failed={statsFailed && !stats} />

      {error && (
        <div className="dash-error" role="alert">
          <Icon name="alertTriangle" size={16} />
          <span>Could not load your projects: {error}</span>
          <Button onClick={() => refresh()}>Retry</Button>
        </div>
      )}

      {empty ? (
        <ProjectEmptyState />
      ) : (
        <section className="dash-section" aria-labelledby="all-projects">
          <div className="dash-section-head">
            <h2 id="all-projects">
              All projects {loaded && projects.length > 0 && <span className="dash-count">{projects.length}</span>}
            </h2>
            <div className="dash-search">
              <Icon name="search" size={15} />
              <input
                type="search"
                placeholder="Search projects"
                aria-label="Search projects"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Escape" && setQuery("")}
              />
            </div>
          </div>

          {!loaded ? (
            <ProjectListSkeleton />
          ) : visible.length === 0 && projects.length > 0 ? (
            <div className="dash-no-results">
              <p>
                No projects match <strong>“{query}”</strong>.
              </p>
              <Button onClick={() => setQuery("")}>Clear search</Button>
            </div>
          ) : (
            visible.length > 0 && <ProjectList projects={visible} />
          )}
        </section>
      )}
    </div>
  );
}

import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import Button from "../../../components/ui/Button";
import { Alert, EmptyState, LoadingState } from "../../../components/ui/FeedbackStates";
import Icon, { type IconName } from "../../../components/ui/Icon";
import { environment } from "../../../config/environment";
import type { Tone } from "../../../config/phaseAndStatusConfig";
import { usePolling } from "../../../lib/hooks/usePolling";
import { routePaths } from "../../../routes/routePaths";
import { useAuthStore } from "../../../store/authStore";
import { useProjectsStore } from "../../../store/projectsStore";
import { projectsApi } from "../../Projects/api/projectsApi";
import type { DashboardStats } from "../../Projects/types/projectTypes";
import { isRunActive } from "../../Workbench/workbenchPresentation";
import ProjectCard from "../components/ProjectCard";

const TILES: { key: keyof DashboardStats; label: string; icon: IconName; tone: Tone | "accent" }[] = [
  { key: "projects", label: "Projects", icon: "layers", tone: "accent" },
  { key: "runs", label: "Migration runs", icon: "pipeline", tone: "neutral" },
  { key: "running", label: "Running now", icon: "refresh", tone: "info" },
  { key: "passed", label: "Passed", icon: "check", tone: "ok" },
  { key: "partially_verified", label: "Partially verified", icon: "beaker", tone: "warn" },
  { key: "failed", label: "Failed", icon: "x", tone: "bad" },
];

export default function DashboardPage() {
  const navigate = useNavigate();
  const user = useAuthStore((s) => s.user);
  const { projects, loaded, error, refresh } = useProjectsStore();
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [query, setQuery] = useState("");
  const anyActive = projects.some((p) => isRunActive(p.latest_run));

  usePolling(
    async () => {
      const [s] = await Promise.all([projectsApi.stats().catch(() => null), refresh()]);
      if (s) setStats(s);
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

  const firstName = (user?.full_name || "").split(" ")[0];

  return (
    <div className="page page-wide">
      <div className="page-head">
        <div>
          <h1>{firstName ? `Welcome back, ${firstName}` : "Your projects"}</h1>
          <p className="muted">Every migration runs through the same verified pipeline: plan, migrate, test, repair.</p>
        </div>
        <Button variant="primary" icon="plus" onClick={() => navigate(routePaths.newProject)}>
          New project
        </Button>
      </div>

      <div className="stat-tiles">
        {TILES.map((t) => (
          <div key={t.key} className={`stat-tile stat-tile-${t.tone}`}>
            <span className="stat-tile-icon">
              <Icon name={t.icon} size={18} />
            </span>
            <div>
              <div className="stat-tile-value">{stats ? stats[t.key] : "–"}</div>
              <div className="stat-tile-label">{t.label}</div>
            </div>
          </div>
        ))}
      </div>

      {error && <Alert>{error}</Alert>}

      <div className="toolbar">
        <h2>Projects</h2>
        <label className="search-box">
          <Icon name="search" />
          <input placeholder="Search projects" value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
      </div>

      {!loaded ? (
        <LoadingState />
      ) : projects.length === 0 ? (
        <div className="card">
          <EmptyState title="No projects yet">
            <p className="muted">Upload a project ZIP, pick a model and let the pipeline migrate and verify it.</p>
            <Button variant="primary" icon="plus" onClick={() => navigate(routePaths.newProject)}>
              Create your first project
            </Button>
          </EmptyState>
        </div>
      ) : visible.length === 0 ? (
        <p className="muted">No project matches “{query}”.</p>
      ) : (
        <div className="project-grid">
          {visible.map((p) => (
            <ProjectCard key={p.id} project={p} />
          ))}
        </div>
      )}
    </div>
  );
}

import { useNavigate } from "react-router-dom";
import { routePaths } from "../../../routes/routePaths";
import MigrationTypeCard from "./MigrationTypeCard";

/** Shown when the user has no projects yet. Both options open the existing project creation flow. */
export default function ProjectEmptyState() {
  const navigate = useNavigate();
  const create = () => navigate(routePaths.newProject);
  return (
    <section className="onboarding" aria-labelledby="onboarding-title">
      <h2 id="onboarding-title">Start your first migration</h2>
      <p className="onboarding-sub">Choose how you want to modernize your application.</p>
      <div className="onboarding-options">
        <MigrationTypeCard
          icon="arrowUpCircle"
          title="Version upgrade"
          description="Upgrade your existing language or framework version while retaining the underlying technology stack."
          from={{ tech: "python", label: "Python 3.8" }}
          to={{ tech: "python", label: "Python 3.12" }}
          onSelect={create}
        />
        <MigrationTypeCard
          icon="gitBranch"
          title="Framework migration"
          description="Transition your application from one framework to another."
          from={{ tech: "flask", label: "Flask" }}
          to={{ tech: "fastapi", label: "FastAPI" }}
          onSelect={create}
        />
      </div>
      <p className="onboarding-foot">Upload your project as a ZIP to get started.</p>
    </section>
  );
}

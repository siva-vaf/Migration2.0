import { useEffect, useState, type ReactNode } from "react";
import { ThemeSwitch } from "../../../components/layout/ThemeSwitch";
import Icon from "../../../components/ui/Icon";
import TechIcon, { type TechName } from "../../../components/ui/TechIcon";
import { brandAssets } from "../../../config/brandAssets";
import { authApi } from "../api/authApi";
import type { AuthProviders } from "../types/authTypes";

interface Side {
  icon: TechName;
  label: string;
}

/** Illustrative examples: the migration itself is described freely per project. */
const TRANSFORMS: { kind: string; from: Side; to: Side }[] = [
  { kind: "Version upgrade", from: { icon: "python", label: "Python 3.8" }, to: { icon: "python", label: "Python 3.12" } },
  { kind: "Framework migration", from: { icon: "flask", label: "Flask" }, to: { icon: "fastapi", label: "FastAPI" } },
];

/** The pipeline's stages (app/graph/build_graph.py), grouped into four steps. */
const LIFECYCLE = [
  { label: "Analyze", detail: "Ingest · discovery · baseline · architecture" },
  { label: "Plan", detail: "Task plan and target runbook" },
  { label: "Migrate", detail: "Code and test generation" },
  { label: "Validate", detail: "Build, tests, repair and quality gate" },
];

function TechSide({ side }: { side: Side }) {
  return (
    <span className="auth-tech">
      <span className="auth-tech-icon">
        <TechIcon name={side.icon} size={16} />
      </span>
      <span className="auth-tech-label">{side.label}</span>
    </span>
  );
}

function BrandPanel() {
  return (
    <aside className="auth-brand">
      <div className="auth-brand-head">
        <span className="brand-logo auth-brand-logo">
          <Icon name="migrate" size={18} />
        </span>
        <div>
          <div className="auth-brand-name">{brandAssets.productName}</div>
          <div className="auth-brand-tagline">{brandAssets.tagline}</div>
        </div>
      </div>

      <div className="auth-brand-main">
        <h1 className="auth-headline">
          Modernize your code.
          <br />
          Move forward with confidence.
        </h1>
        <p className="auth-lede">
          Upgrade application versions, transition between frameworks and validate migrated code through an AI-assisted
          migration pipeline.
        </p>

        <div className="auth-transforms">
          {TRANSFORMS.map((t) => (
            <div key={t.kind} className="auth-transform">
              <span className="auth-transform-kind">{t.kind}</span>
              <div className="auth-transform-row">
                <TechSide side={t.from} />
                <span className="auth-transform-arrow" aria-label="to">
                  <Icon name="arrowRight" size={16} />
                </span>
                <TechSide side={t.to} />
              </div>
            </div>
          ))}
        </div>
        <p className="auth-examples-note">Examples — each project describes its own source and target stack.</p>
      </div>

      <ol className="auth-lifecycle" aria-label="Migration lifecycle">
        {LIFECYCLE.map((step, i) => (
          <li key={step.label}>
            <span className="auth-lifecycle-step">
              <span className="auth-lifecycle-num">{i + 1}</span>
              {step.label}
            </span>
            <span className="auth-lifecycle-detail">{step.detail}</span>
          </li>
        ))}
      </ol>
    </aside>
  );
}

export default function AuthShell({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  return (
    <div className="auth-page">
      <BrandPanel />
      <main className="auth-panel">
        <div className="auth-panel-top">
          <div className="auth-compact-brand">
            <span className="brand-logo">
              <Icon name="migrate" size={16} />
            </span>
            <strong>{brandAssets.productName}</strong>
          </div>
          <ThemeSwitch />
        </div>
        <div className="auth-card">
          <header className="auth-card-head">
            <h1>{title}</h1>
            <p>{subtitle}</p>
          </header>
          {children}
        </div>
      </main>
    </div>
  );
}

/** "Continue with GitHub", shown only when the server has GitHub OAuth configured. */
export function GithubButton() {
  const [providers, setProviders] = useState<AuthProviders | null>(null);
  useEffect(() => {
    authApi.providers().then(setProviders).catch(() => setProviders(null));
  }, []);
  if (!providers?.github) return null;
  return (
    <>
      <a className="btn btn-github btn-block" href={authApi.githubLoginUrl()}>
        <TechIcon name="github" size={18} color="currentColor" />
        Continue with GitHub
      </a>
      <div className="auth-divider">
        <span>or with email</span>
      </div>
    </>
  );
}

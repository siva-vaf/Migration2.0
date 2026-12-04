import { useEffect, useState, type ReactNode } from "react";
import { ThemeSwitch } from "../../../components/layout/AppHeader";
import Icon from "../../../components/ui/Icon";
import { brandAssets } from "../../../config/brandAssets";
import { authApi } from "../api/authApi";
import type { AuthProviders } from "../types/authTypes";

const HIGHLIGHTS = [
  { icon: "pipeline", title: "Agentic pipeline", text: "Discovery, planning, migration, tests and repair, run by our own core." },
  { icon: "beaker", title: "Evidence, not promises", text: "Every verdict is backed by real test runs on both the original and migrated code." },
  { icon: "shield", title: "Keys stay safe", text: "Model API keys are stored encrypted and never written to logs or reports." },
] as const;

export default function AuthShell({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  return (
    <div className="auth-page">
      <section className="auth-hero">
        <div className="brand brand-hero">
          <span className="brand-logo">
            <Icon name="migrate" size={20} />
          </span>
          <div>
            <div className="brand-name">{brandAssets.productName}</div>
            <div className="brand-tagline">{brandAssets.tagline}</div>
          </div>
        </div>
        <h1 className="auth-hero-title">Move whole codebases to a new stack, with proof that they still work.</h1>
        <ul className="auth-highlights">
          {HIGHLIGHTS.map((h) => (
            <li key={h.title}>
              <span className="auth-highlight-icon">
                <Icon name={h.icon} size={18} />
              </span>
              <span>
                <strong>{h.title}</strong>
                <span>{h.text}</span>
              </span>
            </li>
          ))}
        </ul>
      </section>
      <section className="auth-panel">
        <div className="auth-panel-top">
          <ThemeSwitch />
        </div>
        <div className="auth-card">
          <h1>{title}</h1>
          <p className="muted">{subtitle}</p>
          {children}
        </div>
      </section>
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
      <a className="btn btn-secondary btn-block" href={authApi.githubLoginUrl()}>
        <Icon name="github" />
        Continue with GitHub
      </a>
      <div className="auth-divider">
        <span>or with email</span>
      </div>
    </>
  );
}

import { useEffect, useState, type ReactNode } from "react";
import { ThemeSwitch } from "../../../components/layout/AppHeader";
import Icon from "../../../components/ui/Icon";
import { brandAssets } from "../../../config/brandAssets";
import { authApi } from "../api/authApi";
import type { AuthProviders } from "../types/authTypes";

const STAGES = ["Discovery", "Planning", "Migration", "Tests", "Repair"];
const TARGET_CODE = '@router.post(\n  "/orders")';
const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

/** Looping illustration of a migration: source code flows into the target while the stages advance. */
function MigrationDemo() {
  const [stage, setStage] = useState(reducedMotion() ? STAGES.length - 1 : 0);
  const [typed, setTyped] = useState(reducedMotion() ? TARGET_CODE.length : 0);

  useEffect(() => {
    if (reducedMotion()) return;
    const timer = window.setInterval(() => setStage((s) => (s + 1) % (STAGES.length + 1)), 1400);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    if (reducedMotion()) return;
    if (stage === 0) setTyped(0);
    const timer = window.setInterval(() => setTyped((n) => Math.min(TARGET_CODE.length, n + 1)), 70);
    return () => window.clearInterval(timer);
  }, [stage]);

  const done = stage >= STAGES.length;
  const progress = done ? 100 : ((stage + 0.5) / STAGES.length) * 100;
  return (
    <div className="auth-demo" aria-hidden>
      <div className="auth-demo-code">
        <div className="auth-code-card auth-code-source">
          <span className="auth-code-label">legacy / source</span>
          <code>
            class OrderCtrl
            <br />
            extends Controller
          </code>
        </div>
        <div className="auth-code-wire">
          <span />
          <span />
          <span />
        </div>
        <div className="auth-code-card auth-code-target">
          <span className="auth-code-label">target / migrated</span>
          <code>
            {TARGET_CODE.slice(0, typed)}
            <i className="auth-caret" />
          </code>
        </div>
      </div>
      <div className="auth-demo-run">
        <div className="auth-demo-run-head">
          <span className="auth-live">
            <span className="auth-live-dot" />
            Agentic pipeline running
          </span>
          <span className={done ? "auth-pass on" : "auth-pass"}>
            <Icon name="check" size={13} /> tests pass on both sides
          </span>
        </div>
        <div className="auth-demo-track">
          <div className="auth-demo-bar" style={{ width: `${progress}%` }} />
        </div>
        <ol className="auth-demo-stages">
          {STAGES.map((label, i) => (
            <li key={label} className={i < stage ? "done" : i === stage ? "current" : undefined}>
              {label}
            </li>
          ))}
        </ol>
      </div>
      <div className="auth-chips">
        <span>
          <Icon name="beaker" size={13} /> Evidence, not promises
        </span>
        <span>
          <Icon name="shield" size={13} /> Keys encrypted, never logged
        </span>
      </div>
    </div>
  );
}

export default function AuthShell({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  return (
    <div className="auth-page">
      <section className="auth-hero">
        <span className="auth-blob auth-blob-1" aria-hidden />
        <span className="auth-blob auth-blob-2" aria-hidden />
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
        <MigrationDemo />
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

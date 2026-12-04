import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import Button from "../../../components/ui/Button";
import { Alert } from "../../../components/ui/FeedbackStates";
import { TextField } from "../../../components/ui/FormFields";
import { routePaths } from "../../../routes/routePaths";
import { hasValidSession, useAuthStore } from "../../../store/authStore";
import { authApi } from "../api/authApi";
import AuthShell, { GithubButton } from "../components/AuthShell";

export default function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const token = useAuthStore((s) => s.token);
  const expiresAt = useAuthStore((s) => s.expiresAt);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const from = (location.state as { from?: string } | null)?.from ?? routePaths.dashboard;

  if (hasValidSession({ token, expiresAt })) return <Navigate to={from} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await authApi.login({ email: email.trim(), password });
      useAuthStore.getState().setSession(res.access_token, res.expires_at, res.user);
      navigate(from, { replace: true });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell title="Welcome back" subtitle="Sign in to continue to your migration projects.">
      <GithubButton />
      {error && <Alert>{error}</Alert>}
      <form className="auth-form" onSubmit={submit}>
        <TextField label="Email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <TextField
          label="Password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <Button variant="primary" type="submit" disabled={busy} className="btn-block">
          {busy ? "Signing in…" : "Sign in"}
        </Button>
      </form>
      <p className="auth-switch muted">
        New to Migration 2.0? <Link to={routePaths.register}>Create an account</Link>
      </p>
    </AuthShell>
  );
}

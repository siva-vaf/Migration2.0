import { useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router-dom";
import Button from "../../../components/ui/Button";
import { Alert } from "../../../components/ui/FeedbackStates";
import { TextField } from "../../../components/ui/FormFields";
import { routePaths } from "../../../routes/routePaths";
import { hasValidSession, useAuthStore } from "../../../store/authStore";
import { authApi } from "../api/authApi";
import AuthShell, { GithubButton } from "../components/AuthShell";

const MIN_PASSWORD = 8;

export default function RegisterPage() {
  const token = useAuthStore((s) => s.token);
  const expiresAt = useAuthStore((s) => s.expiresAt);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // New accounts continue to Settings → Models to add their API key.
  const [registered, setRegistered] = useState(false);
  const modelsPath = `${routePaths.settings}?tab=models`;
  if (hasValidSession({ token, expiresAt })) return <Navigate to={registered ? modelsPath : routePaths.dashboard} replace />;

  const mismatch = confirm.length > 0 && confirm !== password;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (password.length < MIN_PASSWORD) return setError(`Use at least ${MIN_PASSWORD} characters for the password.`);
    if (password !== confirm) return setError("The passwords do not match.");
    setBusy(true);
    setError(null);
    try {
      const res = await authApi.register({ email: email.trim(), password, full_name: fullName.trim() });
      setRegistered(true);
      useAuthStore.getState().setSession(res.access_token, res.expires_at, res.user);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell title="Create your account" subtitle="Then add your model API key and start your first migration.">
      <GithubButton />
      {error && <Alert>{error}</Alert>}
      <form className="auth-form" onSubmit={submit}>
        <TextField label="Full name" autoComplete="name" value={fullName} onChange={(e) => setFullName(e.target.value)} />
        <TextField label="Email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <TextField
          label="Password"
          type="password"
          autoComplete="new-password"
          required
          hint={`At least ${MIN_PASSWORD} characters`}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <TextField
          label="Confirm password"
          type="password"
          autoComplete="new-password"
          required
          error={mismatch ? "The passwords do not match" : undefined}
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
        />
        <Button variant="primary" type="submit" disabled={busy} className="btn-block">
          {busy ? "Creating account…" : "Create account"}
        </Button>
      </form>
      <p className="auth-switch muted">
        Already have an account? <Link to={routePaths.login}>Sign in</Link>
      </p>
    </AuthShell>
  );
}

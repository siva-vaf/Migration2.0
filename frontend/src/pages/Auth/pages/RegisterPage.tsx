import { useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router-dom";
import Button from "../../../components/ui/Button";
import { Alert } from "../../../components/ui/FeedbackStates";
import Icon from "../../../components/ui/Icon";
import { PasswordField, TextField } from "../../../components/ui/FormFields";
import { routePaths } from "../../../routes/routePaths";
import { hasValidSession, useAuthStore } from "../../../store/authStore";
import { authApi } from "../api/authApi";
import { authErrorMessage, emailError } from "../authMessages";
import AuthShell, { GithubButton } from "../components/AuthShell";

const MIN_PASSWORD = 8;

export default function RegisterPage() {
  const token = useAuthStore((s) => s.token);
  const expiresAt = useAuthStore((s) => s.expiresAt);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [touched, setTouched] = useState({ email: false, password: false, confirm: false });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // New accounts continue to Settings → AI Models to add their API key.
  const [registered, setRegistered] = useState(false);
  const modelsPath = `${routePaths.settings}?tab=models`;
  if (hasValidSession({ token, expiresAt })) return <Navigate to={registered ? modelsPath : routePaths.dashboard} replace />;

  const errors = {
    email: emailError(email),
    password: password.length < MIN_PASSWORD ? `Use at least ${MIN_PASSWORD} characters.` : undefined,
    confirm: !confirm ? "Repeat the password." : confirm !== password ? "The passwords do not match." : undefined,
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setTouched({ email: true, password: true, confirm: true });
    if (errors.email || errors.password || errors.confirm) return;
    setBusy(true);
    setError(null);
    try {
      const res = await authApi.register({ email: email.trim(), password, full_name: fullName.trim() });
      setRegistered(true);
      useAuthStore.getState().setSession(res.access_token, res.expires_at, res.user);
    } catch (err) {
      setError(authErrorMessage(err, "register"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell title="Create your account" subtitle="Then add your model API key and start your first migration.">
      <GithubButton />
      {error && <Alert>{error}</Alert>}
      <form className="auth-form" onSubmit={submit} noValidate>
        <TextField label="Full name" name="name" autoComplete="name" value={fullName} onChange={(e) => setFullName(e.target.value)} />
        <TextField
          label="Email address"
          type="email"
          name="email"
          autoComplete="email"
          inputMode="email"
          placeholder="name@company.com"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          onBlur={() => setTouched((t) => ({ ...t, email: true }))}
          error={touched.email ? errors.email : undefined}
        />
        <PasswordField
          label="Password"
          name="new-password"
          autoComplete="new-password"
          hint={`At least ${MIN_PASSWORD} characters`}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          onBlur={() => setTouched((t) => ({ ...t, password: true }))}
          error={touched.password ? errors.password : undefined}
        />
        <PasswordField
          label="Confirm password"
          name="confirm-password"
          autoComplete="new-password"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          onBlur={() => setTouched((t) => ({ ...t, confirm: true }))}
          error={touched.confirm || (confirm.length > 0 && confirm !== password) ? errors.confirm : undefined}
        />
        <Button variant="primary" type="submit" disabled={busy} className="btn-block btn-lg" aria-busy={busy}>
          {busy ? (
            <>
              <span className="spinner spinner-on-accent" aria-hidden /> Creating account…
            </>
          ) : (
            <>
              Create account <Icon name="arrowRight" />
            </>
          )}
        </Button>
      </form>
      <p className="auth-switch">
        Already have an account? <Link to={routePaths.login}>Sign in</Link>
      </p>
    </AuthShell>
  );
}

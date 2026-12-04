import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import Button from "../../../components/ui/Button";
import { Alert } from "../../../components/ui/FeedbackStates";
import Icon from "../../../components/ui/Icon";
import { PasswordField, TextField } from "../../../components/ui/FormFields";
import { brandAssets } from "../../../config/brandAssets";
import { routePaths } from "../../../routes/routePaths";
import { hasValidSession, useAuthStore } from "../../../store/authStore";
import { authApi } from "../api/authApi";
import { authErrorMessage, emailError } from "../authMessages";
import AuthShell, { GithubButton } from "../components/AuthShell";

export default function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const token = useAuthStore((s) => s.token);
  const expiresAt = useAuthStore((s) => s.expiresAt);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [touched, setTouched] = useState({ email: false, password: false });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const from = (location.state as { from?: string } | null)?.from ?? routePaths.dashboard;

  if (hasValidSession({ token, expiresAt })) return <Navigate to={from} replace />;

  const errors = {
    email: emailError(email),
    password: password ? undefined : "Enter your password.",
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setTouched({ email: true, password: true });
    if (errors.email || errors.password) return;
    setBusy(true);
    setError(null);
    try {
      const res = await authApi.login({ email: email.trim(), password });
      useAuthStore.getState().setSession(res.access_token, res.expires_at, res.user);
      navigate(from, { replace: true });
    } catch (err) {
      setError(authErrorMessage(err, "sign-in"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell title="Welcome back" subtitle="Sign in to your migration workspace.">
      <GithubButton />
      {error && <Alert>{error}</Alert>}
      <form className="auth-form" onSubmit={submit} noValidate>
        <TextField
          label="Email address"
          type="email"
          name="email"
          autoComplete="username email"
          inputMode="email"
          placeholder="name@company.com"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          onBlur={() => setTouched((t) => ({ ...t, email: true }))}
          error={touched.email ? errors.email : undefined}
        />
        <PasswordField
          label="Password"
          name="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          onBlur={() => setTouched((t) => ({ ...t, password: true }))}
          error={touched.password ? errors.password : undefined}
        />
        <Button variant="primary" type="submit" disabled={busy} className="btn-block btn-lg" aria-busy={busy}>
          {busy ? (
            <>
              <span className="spinner spinner-on-accent" aria-hidden /> Signing in…
            </>
          ) : (
            <>
              Sign in <Icon name="arrowRight" />
            </>
          )}
        </Button>
      </form>
      <p className="auth-switch">
        New to {brandAssets.productName}? <Link to={routePaths.register}>Create an account</Link>
      </p>
    </AuthShell>
  );
}

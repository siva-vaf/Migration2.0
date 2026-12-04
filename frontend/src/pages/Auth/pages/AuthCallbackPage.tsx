// GitHub sign-in lands here with the token (or an error) in the URL fragment.
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Alert, LoadingState } from "../../../components/ui/FeedbackStates";
import { routePaths } from "../../../routes/routePaths";
import { useAuthStore } from "../../../store/authStore";
import { authApi } from "../api/authApi";
import AuthShell from "../components/AuthShell";

export default function AuthCallbackPage() {
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  // Read once: the fragment is removed from the address bar right after.
  const [params] = useState(() => new URLSearchParams(window.location.hash.slice(1)));

  useEffect(() => {
    if (window.location.hash) window.history.replaceState(null, "", window.location.pathname);
    const token = params.get("token");
    if (!token) {
      setError(params.get("error") || "GitHub sign-in failed.");
      return;
    }
    useAuthStore.getState().setSession(token, null, null);
    authApi
      .me()
      .then((user) => {
        useAuthStore.getState().setUser(user);
        navigate(routePaths.dashboard, { replace: true });
      })
      .catch((e: Error) => {
        useAuthStore.getState().signOut();
        setError(e.message);
      });
  }, [navigate, params]);

  return (
    <AuthShell title="Signing in with GitHub" subtitle="One moment…">
      {error ? (
        <>
          <Alert>{error}</Alert>
          <Link to={routePaths.login}>Back to sign in</Link>
        </>
      ) : (
        <LoadingState label="Finishing sign-in…" />
      )}
    </AuthShell>
  );
}

// Gate for signed-in pages: sends visitors to the login page and loads the user's server preferences once.
import { useEffect } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { useTheme } from "../../context/ThemeContext";
import { authApi } from "../../pages/Auth/api/authApi";
import { settingsApi } from "../../pages/Settings/api/settingsApi";
import { routePaths } from "../../routes/routePaths";
import { hasValidSession, useAuthStore } from "../../store/authStore";
import { useEditorPreferencesStore } from "../../store/editorPreferencesStore";

export default function RequireAuth() {
  const token = useAuthStore((s) => s.token);
  const expiresAt = useAuthStore((s) => s.expiresAt);
  const signedIn = hasValidSession({ token, expiresAt });
  const location = useLocation();
  const { setPreference } = useTheme();

  useEffect(() => {
    if (!signedIn) return;
    let cancelled = false;
    authApi.me().then((user) => !cancelled && useAuthStore.getState().setUser(user)).catch(() => undefined);
    settingsApi
      .preferences()
      .then((prefs) => {
        if (cancelled) return;
        setPreference(prefs.theme);
        useEditorPreferencesStore.getState().setEditor({
          fontSize: prefs.editor_font_size,
          wordWrap: prefs.editor_word_wrap,
          defaultRepairIterations: prefs.default_max_repair_iterations,
        });
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [signedIn, token, setPreference]);

  useEffect(() => {
    if (!signedIn && token) useAuthStore.getState().signOut(); // expired token
  }, [signedIn, token]);

  if (!signedIn) {
    return <Navigate to={routePaths.login} replace state={{ from: location.pathname + location.search }} />;
  }
  return <Outlet />;
}

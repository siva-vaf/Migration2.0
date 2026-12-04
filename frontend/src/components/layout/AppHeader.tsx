import { Link, useNavigate } from "react-router-dom";
import { useTheme } from "../../context/ThemeContext";
import { settingsApi } from "../../pages/Settings/api/settingsApi";
import { routePaths } from "../../routes/routePaths";
import { useAuthStore } from "../../store/authStore";
import { useProjectsStore } from "../../store/projectsStore";
import Icon from "../ui/Icon";
import UserAvatar from "../ui/UserAvatar";

/**
 * One button: shows the moon in light mode (switch to dark) and the sun in dark mode.
 * With `saveToAccount`, the choice is also stored in the user's preferences.
 */
export function ThemeSwitch({ saveToAccount = false }: { saveToAccount?: boolean }) {
  const { preference, toggle } = useTheme();
  const next = preference === "dark" ? "light" : "dark";
  const onClick = () => {
    toggle();
    if (saveToAccount) {
      settingsApi
        .preferences()
        .then((prefs) => settingsApi.savePreferences({ ...prefs, theme: next }))
        .catch(() => undefined); // the local choice still applies
    }
  };
  return (
    <button
      className="theme-toggle"
      onClick={onClick}
      title={`Switch to ${next} mode`}
      aria-label={`Switch to ${next} mode`}
    >
      <Icon name={preference === "dark" ? "sun" : "moon"} size={17} />
    </button>
  );
}

export default function AppHeader() {
  const user = useAuthStore((s) => s.user);
  const navigate = useNavigate();

  const signOut = () => {
    useAuthStore.getState().signOut();
    useProjectsStore.getState().reset();
    navigate(routePaths.login, { replace: true });
  };

  return (
    <header className="app-header">
      <ThemeSwitch saveToAccount />
      {user && (
        <Link to={routePaths.profile} className="user-chip" title="Profile">
          <UserAvatar user={user} size={28} />
          <span className="user-chip-text">
            <span className="user-chip-name">{user.full_name || user.email}</span>
            {user.role && <span className="user-chip-role">{user.role}</span>}
          </span>
        </Link>
      )}
      <button className="btn btn-ghost" onClick={signOut} title="Sign out">
        <Icon name="logout" />
        <span className="hide-sm">Sign out</span>
      </button>
    </header>
  );
}

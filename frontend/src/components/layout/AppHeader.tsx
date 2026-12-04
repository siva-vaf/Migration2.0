import { Link, useNavigate } from "react-router-dom";
import { useTheme, type ThemePreference } from "../../context/ThemeContext";
import { routePaths } from "../../routes/routePaths";
import { useAuthStore } from "../../store/authStore";
import { useProjectsStore } from "../../store/projectsStore";
import { classNames } from "../../utils/classNames";
import Icon, { type IconName } from "../ui/Icon";
import UserAvatar from "../ui/UserAvatar";

const THEME_OPTIONS: { value: ThemePreference; icon: IconName; label: string }[] = [
  { value: "light", icon: "sun", label: "Light" },
  { value: "dark", icon: "moon", label: "Dark" },
  { value: "system", icon: "monitor", label: "System" },
];

export function ThemeSwitch() {
  const { preference, setPreference } = useTheme();
  return (
    <div className="theme-switch" role="group" aria-label="Theme">
      {THEME_OPTIONS.map((opt) => (
        <button
          key={opt.value}
          className={classNames(preference === opt.value && "on")}
          onClick={() => setPreference(opt.value)}
          title={opt.label}
          aria-pressed={preference === opt.value}
        >
          <Icon name={opt.icon} />
        </button>
      ))}
    </div>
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
      <ThemeSwitch />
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

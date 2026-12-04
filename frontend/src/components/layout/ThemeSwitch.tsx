import { useTheme } from "../../context/ThemeContext";
import { settingsApi } from "../../pages/Settings/api/settingsApi";
import Icon from "../ui/Icon";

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
    <button className="theme-toggle" onClick={onClick} title={`Switch to ${next} mode`} aria-label={`Switch to ${next} mode`}>
      <Icon name={preference === "dark" ? "sun" : "moon"} size={17} />
    </button>
  );
}

export default ThemeSwitch;

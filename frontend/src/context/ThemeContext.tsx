import { createContext, useCallback, useContext, useEffect, type ReactNode } from "react";
import { usePersistentState } from "../lib/hooks/usePersistentState";

export type ThemePreference = "light" | "dark";

interface ThemeContextValue {
  preference: ThemePreference;
  resolved: ThemePreference;
  /** Accepts the legacy "system" value (from older saved settings) and maps it to the OS theme. */
  setPreference: (p: ThemePreference | "system") => void;
  toggle: () => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

const osTheme = (): ThemePreference =>
  typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";

const normalize = (p: string): ThemePreference => (p === "light" || p === "dark" ? p : osTheme());

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [stored, setStored] = usePersistentState<string>("theme", osTheme());
  const preference = normalize(stored);

  useEffect(() => {
    document.documentElement.dataset.theme = preference;
    if (stored !== preference) setStored(preference); // migrate an old "system" value
  }, [preference, stored, setStored]);

  const setPreference = useCallback((p: ThemePreference | "system") => setStored(normalize(p)), [setStored]);
  const toggle = useCallback(() => setStored((p) => (normalize(p) === "dark" ? "light" : "dark")), [setStored]);

  return (
    <ThemeContext.Provider value={{ preference, resolved: preference, setPreference, toggle }}>{children}</ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used inside ThemeProvider");
  return ctx;
}

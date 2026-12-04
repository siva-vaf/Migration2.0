import { useEffect, useState } from "react";
import { Outlet } from "react-router-dom";
import { classNames } from "../../utils/classNames";
import AppSidebar from "./AppSidebar";
import WorkspaceHeader from "./WorkspaceHeader";

const STORAGE_KEY = "stackshift.sidebar.collapsed";
const TABLET = "(max-width: 1024px)";

/**
 * Collapsed state. On desktop widths: the user's saved choice (expanded by default).
 * On tablet widths: collapsed, unless opened while narrow. Widening again restores the saved choice.
 */
function useSidebarCollapsed(): [boolean, () => void] {
  const [desktopCollapsed, setDesktopCollapsed] = useState(() => localStorage.getItem(STORAGE_KEY) === "1");
  const [narrow, setNarrow] = useState(() => window.matchMedia(TABLET).matches);
  const [narrowCollapsed, setNarrowCollapsed] = useState(true);
  useEffect(() => {
    const mq = window.matchMedia(TABLET);
    const onChange = (e: MediaQueryListEvent) => {
      setNarrow(e.matches);
      setNarrowCollapsed(true);
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  const toggle = () => {
    if (narrow) {
      setNarrowCollapsed((c) => !c);
      return;
    }
    const next = !desktopCollapsed;
    localStorage.setItem(STORAGE_KEY, next ? "1" : "0");
    setDesktopCollapsed(next);
  };
  return [narrow ? narrowCollapsed : desktopCollapsed, toggle];
}

export default function AppLayout() {
  const [collapsed, toggle] = useSidebarCollapsed();
  return (
    <div className={classNames("app-layout", collapsed && "sidebar-collapsed")}>
      <AppSidebar collapsed={collapsed} onToggle={toggle} />
      <div className="app-main">
        <WorkspaceHeader />
        <main className="app-content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

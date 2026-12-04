import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { brandAssets } from "../../config/brandAssets";
import { sidebarNavigation } from "../../config/sidebarNavigation";
import { runDotTone } from "../../pages/Workbench/workbenchPresentation";
import { routePaths, workbenchPath } from "../../routes/routePaths";
import { useAuthStore } from "../../store/authStore";
import { useProjectsStore } from "../../store/projectsStore";
import { classNames } from "../../utils/classNames";
import Icon from "../ui/Icon";
import UserAvatar from "../ui/UserAvatar";

const RECENT_COUNT = 6;

export default function AppSidebar({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const { pathname } = useLocation();
  const projects = useProjectsStore((s) => s.projects);
  const loaded = useProjectsStore((s) => s.loaded);
  const refresh = useProjectsStore((s) => s.refresh);

  useEffect(() => {
    if (!loaded) refresh();
  }, [loaded, refresh]);

  const recent = [...projects].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, RECENT_COUNT);

  return (
    <aside className={classNames("app-sidebar", collapsed && "collapsed")} aria-label="Main navigation">
      <div className="sb-head">
        <Link to={routePaths.dashboard} className="sb-brand" title={brandAssets.productName}>
          <span className="brand-logo sb-logo">
            <Icon name="migrate" size={16} />
          </span>
          <span className="sb-brand-text">
            <span className="sb-brand-name">{brandAssets.productName}</span>
            <span className="sb-brand-sub">Migration workspace</span>
          </span>
        </Link>
        <button
          type="button"
          className="sb-collapse"
          onClick={onToggle}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-expanded={!collapsed}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
        >
          <Icon name={collapsed ? "panelLeftOpen" : "panelLeftClose"} size={16} />
        </button>
      </div>

      <div className="sb-scroll">
        <div className="sb-section">Workspace</div>
        <nav className="sb-nav">
          {sidebarNavigation.map((link) => (
            <NavLink
              key={link.to}
              to={link.to}
              end
              title={collapsed ? link.label : undefined}
              className={({ isActive }) =>
                classNames("sb-link", (isActive || link.alsoActiveOn?.includes(pathname)) && "active")
              }
            >
              <Icon name={link.icon} size={16} />
              <span className="sb-label">{link.label}</span>
            </NavLink>
          ))}
        </nav>

        {!collapsed && (
          <>
            <div className="sb-section">Recent projects</div>
            {!loaded ? (
              <div className="sb-empty">Loading…</div>
            ) : recent.length === 0 ? (
              <div className="sb-empty">No recent projects</div>
            ) : (
              <nav className="sb-nav" aria-label="Recent projects">
                {recent.map((project) => (
                  <NavLink
                    key={project.id}
                    to={workbenchPath(project.id)}
                    className={({ isActive }) => classNames("sb-link sb-recent", isActive && "active")}
                    title={`${project.name} · ${project.migration_type}`}
                  >
                    <span className={classNames("dot", `dot-${runDotTone(project.latest_run)}`)} aria-hidden />
                    <span className="sb-label">{project.name}</span>
                  </NavLink>
                ))}
              </nav>
            )}
          </>
        )}
      </div>

      <AccountMenu collapsed={collapsed} />
    </aside>
  );
}

function AccountMenu({ collapsed }: { collapsed: boolean }) {
  const user = useAuthStore((s) => s.user);
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (!user) return null;

  const signOut = () => {
    useAuthStore.getState().signOut();
    useProjectsStore.getState().reset();
    navigate(routePaths.login, { replace: true });
  };

  return (
    <div className="sb-account" ref={ref}>
      {open && (
        <div className="sb-menu" role="menu">
          <div className="sb-menu-head">
            <strong>{user.full_name || user.email}</strong>
            {user.full_name && <span>{user.email}</span>}
          </div>
          <Link to={routePaths.profile} className="sb-menu-item" role="menuitem" onClick={() => setOpen(false)}>
            <Icon name="user" size={15} /> Profile
          </Link>
          <Link to={routePaths.settings} className="sb-menu-item" role="menuitem" onClick={() => setOpen(false)}>
            <Icon name="settings" size={15} /> Settings
          </Link>
          <button type="button" className="sb-menu-item" role="menuitem" onClick={signOut}>
            <Icon name="logout" size={15} /> Sign out
          </button>
        </div>
      )}
      <button
        type="button"
        className="sb-account-btn"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        title={collapsed ? user.full_name || user.email : undefined}
      >
        <UserAvatar user={user} size={28} />
        <span className="sb-account-text">
          <span className="sb-account-name">{user.full_name || user.email}</span>
          <span className="sb-account-mail">{user.full_name ? user.email : user.role}</span>
        </span>
        <Icon name="chevronsUpDown" size={14} className="sb-account-caret" />
      </button>
    </div>
  );
}

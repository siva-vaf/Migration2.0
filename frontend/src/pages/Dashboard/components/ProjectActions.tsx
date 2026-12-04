import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Link } from "react-router-dom";
import Icon, { type IconName } from "../../../components/ui/Icon";
import { workbenchPath } from "../../../routes/routePaths";
import type { Project } from "../../Projects/types/projectTypes";
import { isRunActive } from "../../Workbench/workbenchPresentation";

interface Action {
  label: string;
  icon: IconName;
  to: string;
}

/** Shortcuts into the project's latest run: the workbench tabs that exist for it. */
function actionsFor(project: Project): Action[] {
  const run = project.latest_run;
  if (!run) return [];
  const actions: Action[] = [{ label: "View pipeline", icon: "pipeline", to: workbenchPath(project.id, "pipeline", run.id) }];
  if (!isRunActive(run)) {
    actions.push(
      { label: "View results", icon: "barChart", to: workbenchPath(project.id, "results", run.id) },
      { label: "View code changes", icon: "diff", to: workbenchPath(project.id, "diff", run.id) }
    );
  }
  return actions;
}

/** The three-dot menu of a project card. Arrow keys move, Escape closes and returns focus. */
export default function ProjectActions({ project }: { project: Project }) {
  const actions = actionsFor(project);
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menuId = `project-actions-${project.id}`;

  const items = () => Array.from(root.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);

  useEffect(() => {
    if (!open) return;
    items()[0]?.focus();
    const onDown = (e: MouseEvent) => root.current && !root.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  if (actions.length === 0) return <span className="pactions-spacer" aria-hidden />;

  const onKeyDown = (e: KeyboardEvent) => {
    const list = items();
    const at = list.indexOf(document.activeElement as HTMLElement);
    const focus = (i: number) => list[(i + list.length) % list.length]?.focus();
    if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
      trigger.current?.focus();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      focus(at + 1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      focus(at - 1);
    } else if (e.key === "Home") {
      e.preventDefault();
      focus(0);
    } else if (e.key === "End") {
      e.preventDefault();
      focus(list.length - 1);
    } else if (e.key === "Tab") {
      setOpen(false);
    }
  };

  return (
    <div className="pactions" ref={root} onKeyDown={onKeyDown}>
      <button
        ref={trigger}
        type="button"
        className="icon-btn"
        aria-label={`Actions for ${project.name}`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && !open) {
            e.preventDefault();
            setOpen(true);
          }
        }}
      >
        <Icon name="moreHorizontal" size={18} strokeWidth={3} />
      </button>
      {open && (
        <div className="pactions-menu" role="menu" id={menuId} aria-label={`Actions for ${project.name}`}>
          {actions.map((a) => (
            <Link key={a.label} to={a.to} role="menuitem" className="pactions-item" tabIndex={-1} onClick={() => setOpen(false)}>
              <Icon name={a.icon} size={15} />
              {a.label}
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

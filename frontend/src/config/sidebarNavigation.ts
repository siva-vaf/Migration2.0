import { routePaths } from "../routes/routePaths";
import type { IconName } from "../components/ui/Icon";

export interface SidebarLink {
  label: string;
  to: string;
  icon: IconName;
  /** Other paths on which this link shows as active. */
  alsoActiveOn?: string[];
}

export const sidebarNavigation: SidebarLink[] = [
  // New projects are started from the dashboard ("+ New project" and the migration cards).
  { label: "Projects", to: routePaths.dashboard, icon: "folder", alsoActiveOn: [routePaths.newProject] },
  { label: "Settings", to: routePaths.settings, icon: "settings" },
  { label: "Profile", to: routePaths.profile, icon: "user" },
];

import { routePaths } from "../routes/routePaths";
import type { IconName } from "../components/ui/Icon";

export interface SidebarLink {
  label: string;
  to: string;
  icon: IconName;
}

export const sidebarNavigation: SidebarLink[] = [
  { label: "Projects", to: routePaths.dashboard, icon: "folder" },
  { label: "New project", to: routePaths.newProject, icon: "plus" },
  { label: "Settings", to: routePaths.settings, icon: "settings" },
  { label: "Profile", to: routePaths.profile, icon: "user" },
];

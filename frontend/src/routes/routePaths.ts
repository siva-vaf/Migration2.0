export const routePaths = {
  root: "/",
  login: "/login",
  register: "/register",
  authCallback: "/auth/callback",
  dashboard: "/",
  newProject: "/projects/new",
  workbench: "/projects/:projectId",
  settings: "/settings",
  profile: "/profile",
} as const;

export type WorkbenchTab = "studio" | "architecture" | "pipeline" | "diff" | "results";

export const workbenchPath = (projectId: string, tab?: WorkbenchTab, runId?: string) => {
  const params = new URLSearchParams();
  if (tab) params.set("tab", tab);
  if (runId) params.set("run", runId);
  const query = params.toString();
  return `/projects/${encodeURIComponent(projectId)}${query ? `?${query}` : ""}`;
};

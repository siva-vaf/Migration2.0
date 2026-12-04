// The signed-in user's projects, shared by the dashboard and the sidebar.
import { create } from "zustand";
import { projectsApi } from "../pages/Projects/api/projectsApi";
import type { Project } from "../pages/Projects/types/projectTypes";

interface ProjectsState {
  projects: Project[];
  loaded: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  upsert: (project: Project) => void;
  remove: (id: string) => void;
  reset: () => void;
}

export const useProjectsStore = create<ProjectsState>()((set) => ({
  projects: [],
  loaded: false,
  error: null,
  refresh: async () => {
    try {
      set({ projects: await projectsApi.list(), loaded: true, error: null });
    } catch (e) {
      set({ loaded: true, error: (e as Error).message });
    }
  },
  upsert: (project) =>
    set((s) => ({ projects: [project, ...s.projects.filter((p) => p.id !== project.id)] })),
  remove: (id) => set((s) => ({ projects: s.projects.filter((p) => p.id !== id) })),
  reset: () => set({ projects: [], loaded: false, error: null }),
}));

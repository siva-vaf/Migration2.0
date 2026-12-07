import { backendHttpClient } from "../../../lib/backendHttpClient";
import type { GitHubRepo, GitHubStatus } from "../types/projectTypes";

const G = "/api/github";

/** The user's GitHub connection, for importing a repository as a project's code. */
export const githubApi = {
  status: () => backendHttpClient.get<GitHubStatus>(`${G}/status`),
  /** GitHub's authorize URL; the browser goes there and comes back to `returnTo`. */
  connect: (returnTo: string) => backendHttpClient.post<{ url: string }>(`${G}/connect`, { return_to: returnTo }),
  disconnect: () => backendHttpClient.delete(`${G}/connection`),
  repos: () => backendHttpClient.get<GitHubRepo[]>(`${G}/repos`),
  branches: (fullName: string) => backendHttpClient.get<{ branches: string[] }>(`${G}/repos/${fullName}/branches`),
};

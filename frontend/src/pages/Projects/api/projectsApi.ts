import { backendHttpClient } from "../../../lib/backendHttpClient";
import type {
  ArchitectureGraph,
  CodebaseSource,
  DashboardStats,
  FileContent,
  FileChange,
  FileDiff,
  NewProjectFields,
  Project,
  ProjectAsset,
  Run,
  RunEvent,
  RunReport,
  RunSummary,
  RunTestResult,
  SourceFile,
  StartRunOptions,
} from "../types/projectTypes";

const P = "/api/projects";
const R = "/api/runs";
const q = (path: string) => `?path=${encodeURIComponent(path)}`;

export const projectsApi = {
  stats: () => backendHttpClient.get<DashboardStats>(`${P}/stats`),
  list: () => backendHttpClient.get<Project[]>(P),
  get: (id: string) => backendHttpClient.get<Project>(`${P}/${id}`),
  create: (fields: NewProjectFields, source: CodebaseSource, technicalDocument: File | null) => {
    const form = new FormData();
    Object.entries(fields).forEach(([k, v]) => form.append(k, v.trim()));
    if (source.kind === "upload") form.append("source_archive", source.file);
    else {
      form.append("github_repo", source.repo);
      form.append("github_branch", source.branch);
    }
    if (technicalDocument) form.append("technical_document", technicalDocument);
    return backendHttpClient.postForm<Project>(P, form);
  },
  update: (id: string, patch: Partial<NewProjectFields>) => backendHttpClient.patch<Project>(`${P}/${id}`, patch),
  remove: (id: string) => backendHttpClient.delete(`${P}/${id}`),
  sourceFiles: (id: string) => backendHttpClient.get<SourceFile[]>(`${P}/${id}/source-files`),
  sourceFile: (id: string, path: string) => backendHttpClient.get<FileContent>(`${P}/${id}/source-files/content${q(path)}`),
  downloadAsset: (id: string, kind: ProjectAsset["kind"], name: string) =>
    backendHttpClient.download(`${P}/${id}/assets/${kind}`, name),
  architecture: (id: string) => backendHttpClient.get<ArchitectureGraph>(`${P}/${id}/architecture`),
  runs: (id: string) => backendHttpClient.get<RunSummary[]>(`${P}/${id}/runs`),
  startRun: (id: string, options: StartRunOptions) => backendHttpClient.post<RunSummary>(`${P}/${id}/runs`, options),
};

export const runsApi = {
  get: (id: string) => backendHttpClient.get<Run>(`${R}/${id}`),
  /** Continue a paused run from where it stopped, with the current primary and fallback model. */
  resume: (id: string) => backendHttpClient.post<Run>(`${R}/${id}/resume`),
  /** Paused run: ask its models again (the server does it at most every 15 minutes). */
  checkModels: (id: string) => backendHttpClient.post<Run>(`${R}/${id}/check-models`),
  /** End a paused run and keep its partial results. */
  stop: (id: string) => backendHttpClient.post<Run>(`${R}/${id}/stop`),
  events: (id: string, after: number) => backendHttpClient.get<RunEvent[]>(`${R}/${id}/events?after=${after}`),
  report: (id: string) => backendHttpClient.get<RunReport>(`${R}/${id}/report`),
  document: (id: string, name: string) => backendHttpClient.getText(`${R}/${id}/documents/${encodeURIComponent(name)}`),
  tests: (id: string) => backendHttpClient.get<RunTestResult[]>(`${R}/${id}/tests`),
  files: (id: string) => backendHttpClient.get<FileChange[]>(`${R}/${id}/files`),
  file: (id: string, path: string) => backendHttpClient.get<FileDiff>(`${R}/${id}/files/content${q(path)}`),
  architecture: (id: string) => backendHttpClient.get<ArchitectureGraph>(`${R}/${id}/architecture`),
  download: (id: string) => backendHttpClient.download(`${R}/${id}/download`, `migration_${id}.zip`),
};

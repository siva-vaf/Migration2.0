// Labels and tones for runs and file changes.
import { FINISHED_JOB_STATUSES, type Tone } from "../../config/phaseAndStatusConfig";
import { jobStatusBadge, overallStatusBadge } from "../Migrations/migrationPresentation";
import type { FileChangeKind, RunSummary } from "../Projects/types/projectTypes";

/** Not finished yet: queued, running or paused (a paused run still blocks a new run of the project). */
export const isRunActive = (run: Pick<RunSummary, "status"> | null | undefined) =>
  !!run && !FINISHED_JOB_STATUSES.has(run.status);

/** Actually working right now (paused runs change only when the user resumes or stops them). */
export const isRunWorking = (run: Pick<RunSummary, "status"> | null | undefined) =>
  !!run && (run.status === "queued" || run.status === "running");

/** Badge for a run: the verdict once finished, otherwise the live status. */
export function runBadge(run: RunSummary): { tone: Tone; label: string } {
  if (isRunActive(run)) return jobStatusBadge(run.status);
  return run.overall_status ? overallStatusBadge(run.overall_status) : jobStatusBadge(run.status);
}

export function runDotTone(run: RunSummary | null | undefined): Tone {
  if (!run) return "neutral";
  return isRunActive(run) ? "info" : runBadge(run).tone;
}

export const fileChangeMeta: Record<FileChangeKind, { letter: string; tone: Tone; label: string }> = {
  added: { letter: "A", tone: "ok", label: "Added" },
  modified: { letter: "M", tone: "warn", label: "Modified" },
  deleted: { letter: "D", tone: "bad", label: "Deleted" },
  unchanged: { letter: "", tone: "neutral", label: "Unchanged" },
};

/** Language label from a file name, shown in the code viewer header. */
export function languageOf(path: string): string {
  const ext = path.split(".").pop()?.toLowerCase() ?? "";
  const map: Record<string, string> = {
    py: "Python", js: "JavaScript", jsx: "JavaScript (JSX)", ts: "TypeScript", tsx: "TypeScript (TSX)", java: "Java",
    kt: "Kotlin", cs: "C#", go: "Go", rb: "Ruby", php: "PHP", rs: "Rust", json: "JSON", md: "Markdown", yml: "YAML",
    yaml: "YAML", toml: "TOML", xml: "XML", html: "HTML", css: "CSS", scss: "SCSS", sql: "SQL", sh: "Shell", txt: "Text",
    cfg: "Config", ini: "INI", gradle: "Gradle",
  };
  return map[ext] ?? (ext ? ext.toUpperCase() : "Text");
}

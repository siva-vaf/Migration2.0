import type { JobStatus, OverallStatus, TestOutcome } from "../pages/Migrations/types/migrationTypes";

export type Tone = "ok" | "warn" | "bad" | "info" | "neutral";

/** Pipeline steps shown in the progress stepper, in order. */
export const pipelineSteps: { key: string; label: string; phases: string[] }[] = [
  { key: "ingest", label: "Ingest", phases: ["ingest"] },
  { key: "discovery", label: "Discovery", phases: ["discovery"] },
  { key: "baseline", label: "Baseline", phases: ["baseline"] },
  { key: "architecture", label: "Architecture", phases: ["architecture"] },
  { key: "planning", label: "Planning", phases: ["planning"] },
  { key: "migration", label: "Migration", phases: ["migration"] },
  { key: "test_generation", label: "Test generation", phases: ["test_generation"] },
  { key: "build_and_test", label: "Build & test", phases: ["build_and_test"] },
  { key: "repair", label: "Repair", phases: ["root_cause", "repair", "remigrate"] },
  { key: "quality_gate", label: "Quality gate", phases: ["quality_gate"] },
  { key: "package", label: "Package", phases: ["report_and_package", "done"] },
];

export const FINISHED_JOB_STATUSES: ReadonlySet<JobStatus> = new Set<JobStatus>(["completed", "failed"]);

export const jobStatusTone: Record<JobStatus, Tone> = {
  queued: "neutral",
  running: "info",
  paused: "warn",
  completed: "ok",
  failed: "bad",
};

export const overallStatusConfig: Record<OverallStatus, { tone: Tone; label: string; description: string }> = {
  PASSED: { tone: "ok", label: "Passed", description: "Every test passed in the migrated project, with real test evidence." },
  PARTIALLY_VERIFIED: {
    tone: "warn",
    label: "Partially verified",
    description: "Everything that ran passed, but some evidence is missing.",
  },
  FAILED: { tone: "bad", label: "Failed", description: "The build failed or tests fail in the migrated project." },
};

export const testOutcomeTone: Record<TestOutcome, Tone> = {
  passed: "ok",
  failed: "bad",
  error: "bad",
  missing: "bad",
  skipped: "neutral",
  not_run: "neutral",
};

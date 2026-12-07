// Mirrors backend/app/schemas.py (SubmitResponse, JobStatusResponse, TestReport).

/** "paused": every model was unavailable; the run waits for Resume (or Stop). */
export type JobStatus = "queued" | "running" | "paused" | "completed" | "failed";
export type OverallStatus = "PASSED" | "PARTIALLY_VERIFIED" | "FAILED";
export type TestOutcome = "passed" | "failed" | "error" | "skipped" | "not_run" | "missing";

export interface JobLinks {
  self: string;
  report: string;
  download: string;
}

export interface SubmitResponse {
  job_id: string;
  status: JobStatus;
  links: JobLinks;
}

export interface JobEvent {
  ts: string;
  phase: string;
  level: "info" | "warning" | "error" | string;
  message: string;
}

export interface JobStatusResponse {
  job_id: string;
  status: JobStatus;
  phase: string;
  progress: number;
  overall_status: OverallStatus | null;
  migration_type: string;
  created_at: string;
  updated_at: string;
  errors: string[];
  recent_events: JobEvent[];
  links: JobLinks;
}

export interface TestTotals {
  total: number;
  passed: number;
  failed: number;
  skipped: number;
  errors: number;
}

export interface PerTestEntry {
  name: string;
  baseline_result: TestOutcome;
  target_result: TestOutcome;
  generated: boolean;
}

export interface CommandRecord {
  cmd: string;
  exit_code: number | null;
  duration_s: number;
  phase: string;
  timed_out: boolean;
  log: string;
  /** The executable is not installed where the backend runs. */
  not_found?: boolean;
}

export interface RejectedCommand {
  cmd: string;
  reason: string;
  phase: string;
}

export interface RepairIterationRecord {
  iteration: number;
  kind: string;
  failures_addressed: string[];
  files_changed: string[];
  rejected_patches: string[];
  rolled_back: boolean;
  notes: string[];
}

export interface IterationRecord {
  iteration: number;
  kind: "initial" | "repair" | "remigration";
  build_ok: boolean;
  static_ok: boolean;
  static_issues: number;
  passed: number;
  failed: number;
  errors: number;
  total: number;
  error_groups: number;
}

export interface TokenUsageReport {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  calls: number;
  budget: number;
}

/** A problem found in the run and how to solve it (built from run data by the backend). */
export interface FixSuggestion {
  severity: "high" | "medium" | "low";
  title: string;
  problem: string;
  steps: string[];
  files: string[];
}

export interface TestReport {
  job_id: string;
  migration_type: string;
  source_stack: string;
  target_stack: string;
  model: string;
  fallback_model?: string;
  models_used?: string[];
  overall_status: OverallStatus;
  status_reasons: string[];
  baseline: { available: boolean; reason: string; totals: TestTotals };
  target: { build_ok: boolean; totals: TestTotals };
  per_test: PerTestEntry[];
  generated_tests: string[];
  commands_executed: CommandRecord[];
  rejected_commands: RejectedCommand[];
  repair_iterations: RepairIterationRecord[];
  limitations: string[];
  iterations: IterationRecord[];
  best_iteration: number | null;
  token_usage: TokenUsageReport;
  /** Absent in reports written before fix suggestions existed. */
  fix_suggestions?: FixSuggestion[];
  /** Tools not installed where the backend runs (e.g. "Java (JDK)"); their commands could not run. */
  missing_tools?: string[];
  created_at?: string;
  started_at?: string;
  finished_at?: string;
}

/** Values of the new-migration form (files are kept separately). */
export interface NewMigrationFields {
  migration_type: string;
  source_stack: string;
  target_stack: string;
  gemini_model: string;
  /** Used if the primary model fails (quota, outage ...); empty = no fallback. */
  fallback_model: string;
  gemini_api_key: string;
  /** Key for the fallback model; empty = reuse the primary key. */
  fallback_api_key: string;
  max_repair_iterations: string;
}

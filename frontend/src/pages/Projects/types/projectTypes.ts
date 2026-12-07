// Mirrors backend/app/workbench/schemas.py (projects and runs).
import type { JobStatus, OverallStatus, TestOutcome, TestReport } from "../../Migrations/types/migrationTypes";
import type { ModelSlot } from "../../Settings/types/settingsTypes";

export interface ProjectAsset {
  kind: "source_archive" | "technical_document";
  filename: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
}

/** One model's state while a run is paused. */
export interface PausedModel {
  role: "primary" | "fallback";
  model: string;
  reason: string;
  /** When the provider said the model is back (ISO), or null if it did not say. */
  available_at: string | null;
}

/** Why and since when a run is paused (backend app/jobs/runner.py). */
export interface RunPause {
  kind: "models" | "restart";
  message: string;
  phase: string;
  paused_at: string;
  /** The earliest time a model is expected back, or null. */
  available_at: string | null;
  models: PausedModel[];
}

export interface RunSummary {
  id: string;
  status: JobStatus;
  phase: string;
  progress: number;
  overall_status: OverallStatus | null;
  primary_model: string;
  fallback_model: string;
  created_at: string;
  finished_at: string | null;
  pause?: RunPause | null;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  migration_type: string;
  source_stack: string;
  target_stack: string;
  created_at: string;
  updated_at: string;
  assets: ProjectAsset[];
  latest_run: RunSummary | null;
  run_count: number;
}

export interface DashboardStats {
  projects: number;
  runs: number;
  running: number;
  passed: number;
  partially_verified: number;
  failed: number;
}

export interface NewProjectFields {
  name: string;
  description: string;
  migration_type: string;
  source_stack: string;
  target_stack: string;
}

export interface SourceFile {
  path: string;
  size: number;
}

export interface FileContent {
  path: string;
  text: string | null;
  is_binary: boolean;
  truncated: boolean;
}

export interface StartRunOptions {
  model_slot: ModelSlot;
  use_fallback: boolean;
  max_repair_iterations: number | null;
}

export interface Run extends RunSummary {
  project_id: string;
  max_repair_iterations: number;
  status_reasons: string[];
  models_used: string[];
  token_usage: { total_tokens?: number; calls?: number; budget?: number };
  errors: string[];
  limitations: string[];
  started_at: string | null;
  updated_at: string;
}

export interface RunEvent {
  id: number;
  ts: string;
  phase: string;
  level: string;
  message: string;
}

export type FileChangeKind = "added" | "modified" | "deleted" | "unchanged";

export interface FileChange {
  path: string;
  change: FileChangeKind;
  plan_action: string;
  plan_status: string;
  is_binary: boolean;
  additions: number;
  deletions: number;
}

export interface FileDiff extends FileChange {
  source_text: string | null;
  target_text: string | null;
}

export interface RunTestResult {
  name: string;
  baseline_result: TestOutcome;
  target_result: TestOutcome;
  generated: boolean;
  message: string;
}

export interface RunReport {
  test_report: TestReport;
  documents: string[];
}

/** Layers and imports of a code base, built by the backend from the files themselves (no model call). */
export interface ArchitectureNode {
  id: string;
  label: string;
  layer: string;
  language: string;
  /** More than 1 when large projects are grouped by folder. */
  files: number;
  /** Migrated code only: added / modified / unchanged. */
  change: string;
}

export interface ArchitectureGraph {
  layers: { key: string; label: string }[];
  nodes: ArchitectureNode[];
  edges: { source: string; target: string }[];
  grouped: boolean;
  /** Migrated code only: original code files that no longer exist. */
  removed?: string[];
}

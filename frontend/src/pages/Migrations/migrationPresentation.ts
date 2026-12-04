// Turns backend values into labels and tones for the UI.
import {
  jobStatusTone,
  overallStatusConfig,
  pipelineSteps,
  testOutcomeTone,
  type Tone,
} from "../../config/phaseAndStatusConfig";
import type { JobStatus, OverallStatus, TestOutcome } from "./types/migrationTypes";

export const humanize = (value: string) => value.replaceAll("_", " ");

export function jobStatusBadge(status: JobStatus): { tone: Tone; label: string } {
  return { tone: jobStatusTone[status] ?? "neutral", label: humanize(status) };
}

export function overallStatusBadge(status: OverallStatus): { tone: Tone; label: string } {
  const cfg = overallStatusConfig[status];
  return { tone: cfg?.tone ?? "neutral", label: cfg?.label ?? status };
}

export function testOutcomeBadge(outcome: TestOutcome): { tone: Tone; label: string } {
  return { tone: testOutcomeTone[outcome] ?? "neutral", label: humanize(outcome) };
}

/** Index of the stepper step for a backend phase (-1 if unknown, e.g. "queued"). */
export function stepIndexForPhase(phase: string): number {
  return pipelineSteps.findIndex((s) => s.phases.includes(phase));
}

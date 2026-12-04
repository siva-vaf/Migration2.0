// Short, readable versions of run errors. New backends already send short model errors; runs saved
// before that still hold the provider's raw response, so quota errors are recognised here as well.
import { humanize } from "../Migrations/migrationPresentation";

const LONG = 400;

function waitText(seconds: number): string {
  if (seconds >= 3600) return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`;
  if (seconds >= 60) return `${Math.round(seconds / 60)} min`;
  return `${Math.max(1, Math.round(seconds))} s`;
}

function quotaSummary(text: string): string | null {
  if (!/RESOURCE_EXHAUSTED|quota exhausted/i.test(text)) return null;
  const model = text.match(/model: ([\w.\-/:]+?)[,.\s]/)?.[1];
  const limit = text.match(/limit: (\d+)/)?.[1];
  const delay = Number(text.match(/retryDelay'?"?:\s*'?"?(\d+)s/)?.[1] ?? text.match(/retry in (\d+)s/)?.[1] ?? 0);
  const period = /PerDay/.test(text) ? "daily " : /PerMinute/.test(text) ? "per-minute " : "";
  const tier = /FreeTier/.test(text) ? " (free tier)" : "";
  return (
    `Gemini quota reached${model ? ` for ${model}` : ""}` +
    (limit ? `: ${period}limit of ${limit} requests${tier}` : "") +
    "." +
    (delay ? ` It resets about ${waitText(delay)} after this error.` : "") +
    " Wait for the reset, or use an API key from another Google project, another model, or enable billing."
  );
}

/** `{ summary, hasDetails }`: the summary to show, and whether the full text says more. */
export function summarizeError(text: string): { summary: string; hasDetails: boolean } {
  const step = text.match(/^(\w+) failed: (?:LLMError: )?/);
  const name = step ? humanize(step[1]) : "";
  const prefix = step ? `${name.charAt(0).toUpperCase()}${name.slice(1)} step failed: ` : "";
  const body = step ? text.slice(step[0].length) : text;
  const quota = quotaSummary(body);
  if (quota) return { summary: prefix + quota, hasDetails: true };
  if (body.length <= LONG) return { summary: prefix + body, hasDetails: false };
  const cut = body.slice(0, LONG);
  return { summary: `${prefix}${cut.slice(0, Math.max(cut.lastIndexOf(" "), LONG - 40))}…`, hasDetails: true };
}

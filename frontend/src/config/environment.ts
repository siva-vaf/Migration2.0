// The only reader of VITE_* values. Everything else imports `environment` from here.

function readNumber(value: string | undefined, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

export const environment = {
  /** Backend origin the browser calls; empty = same origin (Vite proxy). No trailing slash. */
  apiBaseUrl: (import.meta.env.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, ""),
  /** Refresh interval for a running job, in milliseconds. */
  statusPollMs: readNumber(import.meta.env.VITE_STATUS_POLL_MS, 2500),
  mode: import.meta.env.MODE,
  isDevelopment: import.meta.env.DEV,
} as const;

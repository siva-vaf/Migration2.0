// All API calls go through this client. It adds the base URL and the login token, turns error
// bodies into readable messages, and signs the user out when the server rejects the token.
import { environment } from "../config/environment";
import { useAuthStore } from "../store/authStore";

export class BackendHttpError extends Error {
  constructor(
    readonly status: number,
    message: string
  ) {
    super(message);
    this.name = "BackendHttpError";
  }
}

type ValidationIssue = { loc?: (string | number)[]; msg?: string };

function describeError(status: number, body: unknown): string {
  const detail = body && typeof body === "object" ? (body as { detail?: unknown }).detail : body;
  if (Array.isArray(detail)) {
    return (detail as ValidationIssue[])
      .map((d) => `${(d.loc ?? []).slice(1).join(".") || "request"}: ${(d.msg ?? "invalid").replace(/^Value error, /, "")}`)
      .join("; ");
  }
  if (typeof detail === "string" && detail) return detail;
  return `Request failed (HTTP ${status})`;
}

export function backendUrl(path: string): string {
  return `${environment.apiBaseUrl}${path}`;
}

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const token = useAuthStore.getState().token;
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let response: Response;
  try {
    response = await fetch(backendUrl(path), { ...init, headers });
  } catch {
    throw new BackendHttpError(0, "Cannot reach the backend. Is it running?");
  }
  if (response.status === 401 && token) useAuthStore.getState().signOut();
  return response;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await send(path, init);
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!response.ok) throw new BackendHttpError(response.status, describeError(response.status, body));
  return body as T;
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

/** Downloads a protected file (the token is sent as a header, never in the URL). */
async function download(path: string, fallbackName: string): Promise<void> {
  const response = await send(path);
  if (!response.ok) {
    const text = await response.text();
    let body: unknown = text;
    try {
      body = JSON.parse(text);
    } catch {
      /* plain text */
    }
    throw new BackendHttpError(response.status, describeError(response.status, body));
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const name = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export const backendHttpClient = {
  get: <T>(path: string) => request<T>(path),
  getText: async (path: string) => {
    const response = await send(path);
    const text = await response.text();
    if (!response.ok) throw new BackendHttpError(response.status, describeError(response.status, text));
    return text;
  },
  post: <T>(path: string, body?: unknown) => request<T>(path, json("POST", body)),
  put: <T>(path: string, body: unknown) => request<T>(path, json("PUT", body)),
  patch: <T>(path: string, body: unknown) => request<T>(path, json("PATCH", body)),
  delete: <T = void>(path: string) => request<T>(path, { method: "DELETE" }),
  postForm: <T>(path: string, form: FormData) => request<T>(path, { method: "POST", body: form }),
  download,
  url: backendUrl,
};

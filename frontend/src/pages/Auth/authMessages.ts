// Turns auth API failures into short, user-facing messages. The server's own message is kept
// when there is no better wording for the status.
import { BackendHttpError } from "../../lib/backendHttpClient";

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function emailError(email: string): string | undefined {
  if (!email.trim()) return "Enter your email address.";
  if (!EMAIL_RE.test(email.trim())) return "Enter a valid email address, like name@company.com.";
  return undefined;
}

export function authErrorMessage(err: unknown, action: "sign-in" | "register"): string {
  if (err instanceof BackendHttpError) {
    if (err.status === 0) return "Cannot reach the server. Check your connection and try again.";
    if (action === "sign-in" && err.status === 401) return "The email or password is incorrect.";
    if (action === "register" && err.status === 409) return "An account with this email already exists. Sign in instead.";
    if (err.status === 429) return "Too many attempts. Wait a moment and try again.";
    if (err.status >= 500) return "The server had a problem. Try again in a moment.";
  }
  const message = (err as Error)?.message || "Something went wrong.";
  return message.charAt(0).toUpperCase() + message.slice(1);
}

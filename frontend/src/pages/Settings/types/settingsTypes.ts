// Mirrors backend/app/workbench/schemas.py (settings section).
import type { ThemePreference } from "../../../context/ThemeContext";

export type ProviderId = "gemini" | "openai" | "anthropic" | "azure_openai" | "openai_compatible";
export type ModelLocation = "cloud" | "self_hosted";
export type ModelRole = "primary" | "fallback";

/** One model in the user's vault. */
export interface ModelEntry {
  id: string;
  name: string;
  location: ModelLocation;
  provider: ProviderId;
  model: string;
  base_url: string | null;
  api_version: string | null;
  /** "••••abcd", or "" when no key is stored. The key itself never comes back from the server. */
  api_key_hint: string;
  /** No key stored: the server's own key for this URL (VLLM_API_KEY) is used. */
  uses_server_key: boolean;
  role: ModelRole | null;
  verified_at: string | null;
  updated_at: string;
}

/** One model of the catalog (master list, managed by the admin API) that users choose from. */
export interface CatalogModel {
  id: string;
  provider: ProviderId;
  model: string;
  label: string;
  description: string;
  sort_order: number;
  is_active: boolean;
}

export interface SelfHostedPreset {
  base_url: string;
  model: string;
  has_key: boolean;
}

export interface ModelVault {
  models: ModelEntry[];
  primary_id: string | null;
  fallback_id: string | null;
  /** The server's own model server (VLLM_BASE_URL / VLLM_MODEL in backend/.env), if set. */
  self_hosted_preset: SelfHostedPreset | null;
}

/** Body of POST/PUT /api/settings/models. Omit api_key to keep the stored key. */
export interface ModelDraft {
  name: string;
  location: ModelLocation;
  provider: ProviderId;
  model: string;
  base_url?: string | null;
  api_version?: string | null;
  api_key?: string;
}

export interface ModelRoles {
  primary_id: string | null;
  fallback_id: string | null;
}

/** What a run can use: the API still names them "primary" and "secondary" (RunCreateIn.model_slot). */
export type ModelSlot = "primary" | "secondary";

export interface ModelSlots {
  primary: ModelEntry | null;
  secondary: ModelEntry | null;
}

export interface ModelTestResult {
  ok: boolean;
  message: string;
}

export interface Preferences {
  /** The server also accepts "system" (older settings); the UI maps it to light or dark. */
  theme: ThemePreference | "system";
  editor_font_size: number;
  editor_word_wrap: boolean;
  default_max_repair_iterations: number;
}

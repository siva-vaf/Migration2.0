// Mirrors backend/app/workbench/schemas.py (settings section).
import type { ThemePreference } from "../../../context/ThemeContext";

export type ModelSlot = "primary" | "secondary";

export interface ModelConfig {
  slot: ModelSlot;
  provider: "gemini";
  model: string;
  /** "••••abcd" — the key itself never comes back from the server. */
  api_key_hint: string;
  verified_at: string | null;
  updated_at: string;
}

export interface ModelSlots {
  primary: ModelConfig | null;
  secondary: ModelConfig | null;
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

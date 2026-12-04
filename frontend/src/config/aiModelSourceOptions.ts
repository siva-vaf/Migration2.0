// Gemini models suggested in Settings → AI Models. Any other model id can still be typed in.
export interface AiModelOption {
  id: string;
  label: string;
  hint: string;
}

export const aiModelSourceOptions: AiModelOption[] = [
  { id: "gemini-2.5-pro", label: "Gemini 2.5 Pro", hint: "Best migration quality, slower" },
  { id: "gemini-2.5-flash", label: "Gemini 2.5 Flash", hint: "Balanced" },
  { id: "gemini-2.5-flash-lite", label: "Gemini 2.5 Flash Lite", hint: "Fastest, lowest quality" },
];

export const MAX_REPAIR_ITERATIONS = 6; // backend MIG_MAX_REPAIR_ITERATIONS_CAP default
export const DEFAULT_REPAIR_ITERATIONS = 3;

/** Model providers the backend accepts (ModelConfigIn.provider). Gemini is the only one today. */
export interface AiProviderOption {
  id: "gemini";
  label: string;
  icon: "gemini";
  models: AiModelOption[];
  keyPlaceholder: string;
}

export const aiProviderOptions: AiProviderOption[] = [
  { id: "gemini", label: "Google Gemini", icon: "gemini", models: aiModelSourceOptions, keyPlaceholder: "Paste your Gemini API key" },
];

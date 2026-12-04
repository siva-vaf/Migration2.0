// Gemini models suggested in Settings → Models. Any other model id can still be typed in.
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

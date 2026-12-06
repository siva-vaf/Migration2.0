// Providers and suggested models for Settings → AI Models. Mirrors backend/app/llm/spec.py PROVIDERS.
// Suggestions only help: any model id (or Azure deployment name) can be typed in.
import type { ModelLocation, ProviderId } from "../pages/Settings/types/settingsTypes";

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

const claudeModels: AiModelOption[] = [
  { id: "claude-opus-5-5", label: "Claude Opus 5.5", hint: "Most capable" },
  { id: "claude-sonnet-5-5", label: "Claude Sonnet 5.5", hint: "Balanced speed and quality" },
  { id: "claude-haiku-5-5", label: "Claude Haiku 5.5", hint: "Fastest, lowest cost" },
];

const openaiModels: AiModelOption[] = [
  { id: "gpt-4.1", label: "GPT-4.1", hint: "Or type any model id your key can use" },
  { id: "gpt-4.1-mini", label: "GPT-4.1 mini", hint: "Faster, lower cost" },
  { id: "gpt-4o", label: "GPT-4o", hint: "General purpose" },
];

export const MAX_REPAIR_ITERATIONS = 6; // backend MIG_MAX_REPAIR_ITERATIONS_CAP default
export const DEFAULT_REPAIR_ITERATIONS = 3;

/** Model providers the backend accepts (ModelIn.provider). */
export interface AiProviderOption {
  id: ProviderId;
  label: string;
  location: ModelLocation;
  models: AiModelOption[];
  keyPlaceholder: string;
  needsKey: boolean;
  needsUrl: boolean;
  /** "Model" field label: Azure calls it a deployment. */
  modelLabel: string;
}

export const aiProviderOptions: AiProviderOption[] = [
  {
    id: "anthropic",
    label: "Anthropic",
    location: "cloud",
    models: claudeModels,
    keyPlaceholder: "sk-ant-…",
    needsKey: true,
    needsUrl: false,
    modelLabel: "Model",
  },
  {
    id: "openai",
    label: "OpenAI",
    location: "cloud",
    models: openaiModels,
    keyPlaceholder: "sk-…",
    needsKey: true,
    needsUrl: false,
    modelLabel: "Model",
  },
  {
    id: "gemini",
    label: "Google Gemini",
    location: "cloud",
    models: aiModelSourceOptions,
    keyPlaceholder: "Paste your Gemini API key",
    needsKey: true,
    needsUrl: false,
    modelLabel: "Model",
  },
  {
    id: "azure_openai",
    label: "Azure OpenAI",
    location: "cloud",
    models: [],
    keyPlaceholder: "Paste your Azure OpenAI key",
    needsKey: true,
    needsUrl: true,
    modelLabel: "Deployment name",
  },
  {
    id: "openai_compatible",
    label: "Your own server",
    location: "self_hosted",
    models: [],
    keyPlaceholder: "Leave empty if the server needs no key",
    needsKey: false,
    needsUrl: true,
    modelLabel: "Model",
  },
];

export const providerOption = (id: ProviderId): AiProviderOption =>
  aiProviderOptions.find((p) => p.id === id) ?? aiProviderOptions[0];

export const cloudProviders = aiProviderOptions.filter((p) => p.location === "cloud");

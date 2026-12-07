// Providers for Settings → AI Models. Mirrors backend/app/llm/spec.py PROVIDERS.
// The models themselves come from the model catalog in the database (GET /api/settings/model-catalog),
// which only the admin API changes: users pick from it and cannot type their own model ids.
import type { ModelLocation, ProviderId } from "../pages/Settings/types/settingsTypes";

export const MAX_REPAIR_ITERATIONS = 6; // backend MIG_MAX_REPAIR_ITERATIONS_CAP default
export const DEFAULT_REPAIR_ITERATIONS = 3;

/** Model providers the backend accepts (ModelIn.provider). */
export interface AiProviderOption {
  id: ProviderId;
  label: string;
  location: ModelLocation;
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
    keyPlaceholder: "sk-ant-…",
    needsKey: true,
    needsUrl: false,
    modelLabel: "Model",
  },
  {
    id: "openai",
    label: "OpenAI",
    location: "cloud",
    keyPlaceholder: "sk-…",
    needsKey: true,
    needsUrl: false,
    modelLabel: "Model",
  },
  {
    id: "gemini",
    label: "Google Gemini",
    location: "cloud",
    keyPlaceholder: "Paste your Gemini API key",
    needsKey: true,
    needsUrl: false,
    modelLabel: "Model",
  },
  {
    id: "azure_openai",
    label: "Azure OpenAI",
    location: "cloud",
    keyPlaceholder: "Paste your Azure OpenAI key",
    needsKey: true,
    needsUrl: true,
    modelLabel: "Deployment name",
  },
  {
    id: "openai_compatible",
    label: "Your own server",
    location: "self_hosted",
    keyPlaceholder: "Leave empty if the server needs no key",
    needsKey: false,
    needsUrl: true,
    modelLabel: "Model",
  },
];

export const providerOption = (id: ProviderId): AiProviderOption =>
  aiProviderOptions.find((p) => p.id === id) ?? aiProviderOptions[0];

export const cloudProviders = aiProviderOptions.filter((p) => p.location === "cloud");

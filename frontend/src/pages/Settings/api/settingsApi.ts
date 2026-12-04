import { backendHttpClient } from "../../../lib/backendHttpClient";
import type { ModelConfig, ModelSlot, ModelSlots, ModelTestResult, Preferences } from "../types/settingsTypes";

const BASE = "/api/settings";

export const settingsApi = {
  models: () => backendHttpClient.get<ModelSlots>(`${BASE}/models`),
  saveModel: (slot: ModelSlot, body: { provider: "gemini"; model: string; api_key?: string }) =>
    backendHttpClient.put<ModelConfig>(`${BASE}/models/${slot}`, body),
  removeModel: (slot: ModelSlot) => backendHttpClient.delete(`${BASE}/models/${slot}`),
  testModel: (slot: ModelSlot) => backendHttpClient.post<ModelTestResult>(`${BASE}/models/${slot}/test`),
  preferences: () => backendHttpClient.get<Preferences>(`${BASE}/preferences`),
  savePreferences: (prefs: Preferences) => backendHttpClient.put<Preferences>(`${BASE}/preferences`, prefs),
};

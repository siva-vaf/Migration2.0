import { backendHttpClient } from "../../../lib/backendHttpClient";
import type {
  CatalogModel,
  ModelDraft,
  ModelEntry,
  ModelRoles,
  ModelSlots,
  ModelTestResult,
  ModelVault,
  Preferences,
} from "../types/settingsTypes";

const BASE = "/api/settings";

/** The primary and fallback entries of a vault, as the run options use them. */
export function slotsOf(vault: ModelVault): ModelSlots {
  const find = (id: string | null) => vault.models.find((m) => m.id === id) ?? null;
  return { primary: find(vault.primary_id), secondary: find(vault.fallback_id) };
}

export const settingsApi = {
  models: () => backendHttpClient.get<ModelVault>(`${BASE}/models`),
  /** The models users can choose from (read-only). */
  catalog: () => backendHttpClient.get<CatalogModel[]>(`${BASE}/model-catalog`),
  /** Primary and fallback model, for starting a run. */
  runSlots: async () => slotsOf(await backendHttpClient.get<ModelVault>(`${BASE}/models`)),
  addModel: (body: ModelDraft) => backendHttpClient.post<ModelEntry>(`${BASE}/models`, body),
  updateModel: (id: string, body: ModelDraft) => backendHttpClient.put<ModelEntry>(`${BASE}/models/${id}`, body),
  removeModel: (id: string) => backendHttpClient.delete(`${BASE}/models/${id}`),
  testModel: (id: string) => backendHttpClient.post<ModelTestResult>(`${BASE}/models/${id}/test`),
  /** Test the dialog's fields before saving; with id, an empty key means "the stored key". */
  testDraft: (body: ModelDraft & { id?: string }) => backendHttpClient.post<ModelTestResult>(`${BASE}/models-test`, body),
  setRoles: (roles: ModelRoles) => backendHttpClient.put<ModelVault>(`${BASE}/models-roles`, roles),
  preferences: () => backendHttpClient.get<Preferences>(`${BASE}/preferences`),
  savePreferences: (prefs: Preferences) => backendHttpClient.put<Preferences>(`${BASE}/preferences`, prefs),
};

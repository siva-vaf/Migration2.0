import { useEffect, useId, useState, type FormEvent } from "react";
import Button from "../../../components/ui/Button";
import Icon from "../../../components/ui/Icon";
import Modal from "../../../components/ui/Modal";
import { cloudProviders, providerOption } from "../../../config/aiModelSourceOptions";
import { classNames } from "../../../utils/classNames";
import { settingsApi } from "../api/settingsApi";
import type {
  CatalogModel,
  ModelDraft,
  ModelEntry,
  ModelLocation,
  ModelTestResult,
  ProviderId,
  SelfHostedPreset,
} from "../types/settingsTypes";
import ProviderSelect from "./ProviderSelect";
import SecureApiKeyInput from "./SecureApiKeyInput";

const MAX_KEY_LENGTH = 512; // backend ModelIn.api_key
const MAX_NAME_LENGTH = 80;

type Errors = Partial<Record<"name" | "model" | "url" | "key" | "version" | "form", string>>;

function sameUrl(a: string, b: string) {
  const clean = (u: string) => u.trim().replace(/\/+$/, "").replace(/\/v1$/, "").toLowerCase();
  return !!a && !!b && clean(a) === clean(b);
}

/**
 * Add a model to the vault, or edit one: where it runs (cloud provider or the user's own
 * OpenAI-compatible server), provider, model, URL / API version where needed, key and a name.
 * Models come from the catalog (master list in the database, managed by the admin API): users pick
 * one and cannot type their own. "Test connection" checks the fields before they are saved.
 */
export default function ModelDialog({
  open,
  entry,
  preset,
  catalog,
  takenNames,
  onClose,
  onSaved,
}: {
  open: boolean;
  /** The entry to edit, or null to add one. */
  entry: ModelEntry | null;
  preset: SelfHostedPreset | null;
  /** Active catalog models (all providers). */
  catalog: CatalogModel[];
  /** Names already used by the user's other entries. */
  takenNames: string[];
  onClose: () => void;
  onSaved: (entry: ModelEntry) => void;
}) {
  const formId = useId();
  const [location, setLocation] = useState<ModelLocation>("cloud");
  const [provider, setProvider] = useState<ProviderId>("anthropic");
  const [model, setModel] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [apiVersion, setApiVersion] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [name, setName] = useState("");
  const [nameEdited, setNameEdited] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [busy, setBusy] = useState<"test" | "save" | null>(null);
  const [test, setTest] = useState<ModelTestResult | null>(null);

  const listed = (p: ProviderId) => catalog.filter((m) => m.provider === p);
  const firstModel = (p: ProviderId, prefer?: string) =>
    (prefer && listed(p).some((m) => m.model === prefer) ? prefer : listed(p)[0]?.model) ?? "";

  // Fill the form each time the dialog opens.
  useEffect(() => {
    if (!open) return;
    if (entry) {
      setLocation(entry.location);
      setProvider(entry.provider);
      setModel(entry.model);
      setBaseUrl(entry.base_url ?? "");
      setApiVersion(entry.api_version ?? "");
      setName(entry.name);
      setNameEdited(true);
    } else {
      setLocation("cloud");
      setProvider("anthropic");
      setModel(firstModel("anthropic"));
      setBaseUrl("");
      setApiVersion("");
      setName("");
      setNameEdited(false);
    }
    setApiKey("");
    setErrors({});
    setTest(null);
    setBusy(null);
  }, [open, entry]);

  const option = providerOption(provider);
  const selfHosted = location === "self_hosted";
  // The stored key is kept only while the provider stays the same (the server clears it otherwise).
  const keptKey = entry && entry.provider === provider ? entry.api_key_hint || null : null;
  const serverKey = selfHosted && !!preset?.has_key && sameUrl(baseUrl, preset.base_url);
  // The entry's current model stays selectable even if it was retired from the catalog since.
  const options: { model: string; label: string; description: string }[] = [...listed(provider)];
  if (entry && entry.provider === provider && entry.model && !options.some((m) => m.model === entry.model))
    options.unshift({ model: entry.model, label: entry.model, description: "no longer listed" });
  const chosen = options.find((m) => m.model === model);
  const suggestedName = chosen?.label ?? model.trim();
  const shownName = nameEdited ? name : suggestedName;

  const chooseLocation = (next: ModelLocation) => {
    if (next === location) return;
    setLocation(next);
    setTest(null);
    setErrors({});
    if (next === "self_hosted") {
      setProvider("openai_compatible");
      setBaseUrl(preset?.base_url ?? "");
      setModel(firstModel("openai_compatible", preset?.model));
    } else {
      setProvider("anthropic");
      setBaseUrl("");
      setModel(firstModel("anthropic"));
    }
  };

  const chooseProvider = (next: ProviderId) => {
    if (next === provider) return;
    setProvider(next);
    setModel(firstModel(next));
    setBaseUrl("");
    setApiVersion("");
    setTest(null);
    setErrors({});
  };

  const edit = <T,>(set: (v: T) => void, field: keyof Errors) => (v: T) => {
    set(v);
    setTest(null);
    if (errors[field] || errors.form) setErrors((e) => ({ ...e, [field]: undefined, form: undefined }));
  };

  const draft = (): ModelDraft => ({
    name: shownName.trim(),
    location,
    provider,
    model: model.trim(),
    base_url: option.needsUrl ? baseUrl.trim() : null,
    api_version: provider === "azure_openai" ? apiVersion.trim() || null : null,
    ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
  });

  const check = (forSave: boolean): boolean => {
    const found: Errors = {};
    if (!model || !options.some((m) => m.model === model))
      found.model = options.length
        ? `Choose the ${option.modelLabel.toLowerCase()}.`
        : `No ${option.modelLabel.toLowerCase()} is listed for ${option.label} yet. Ask your administrator to add one.`;
    if (option.needsUrl) {
      const url = baseUrl.trim();
      if (!url)
        found.url = selfHosted ? "Enter your server's URL." : "Enter your Azure OpenAI endpoint.";
      else if (!/^https?:\/\/[^\s/]+/i.test(url)) found.url = "The URL must start with http:// or https://";
    }
    if (provider === "azure_openai" && apiVersion.trim() && !/^[0-9A-Za-z.-]+$/.test(apiVersion.trim()))
      found.version = "Use the version as Azure shows it, e.g. 2024-10-21.";
    if (option.needsKey && !apiKey.trim() && !keptKey) found.key = `Enter your ${option.label} API key.`;
    else if (apiKey.trim().length > MAX_KEY_LENGTH) found.key = `The key is longer than ${MAX_KEY_LENGTH} characters.`;
    if (forSave) {
      const n = shownName.trim();
      if (!n) found.name = "Give this model a name.";
      else if (n.length > MAX_NAME_LENGTH) found.name = `Use at most ${MAX_NAME_LENGTH} characters.`;
      else if (takenNames.some((t) => t.toLowerCase() === n.toLowerCase())) found.name = "Another model already has this name.";
    }
    setErrors(found);
    return Object.keys(found).length === 0;
  };

  const runTest = async () => {
    if (busy || !check(false)) return;
    setBusy("test");
    setTest(null);
    try {
      setTest(await settingsApi.testDraft({ ...draft(), name: shownName.trim() || model.trim(), ...(entry ? { id: entry.id } : {}) }));
    } catch (err) {
      setTest({ ok: false, message: (err as Error).message });
    } finally {
      setBusy(null);
    }
  };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !check(true)) return;
    setBusy("save");
    try {
      const saved = entry ? await settingsApi.updateModel(entry.id, draft()) : await settingsApi.addModel(draft());
      setApiKey(""); // never keep the key in the page after saving
      onSaved(saved);
    } catch (err) {
      const message = (err as Error).message;
      setErrors(/name/i.test(message) && /exist|already|taken/i.test(message) ? { name: message } : { form: message });
    } finally {
      setBusy(null);
    }
  };

  const keyPlaceholder = serverKey ? "Leave empty to use the server's key" : option.keyPlaceholder;

  return (
    <Modal
      open={open}
      wide
      title={entry ? `Edit ${entry.name}` : "Add a model to the vault"}
      onClose={() => !busy && onClose()}
      footer={
        <>
          <Button type="button" onClick={onClose} disabled={busy !== null}>
            Cancel
          </Button>
          <Button type="button" icon="refresh" onClick={runTest} disabled={busy !== null}>
            {busy === "test" ? "Testing…" : "Test connection"}
          </Button>
          <Button variant="primary" type="submit" form={formId} disabled={busy !== null}>
            {busy === "save" ? "Saving…" : entry ? "Save changes" : "Add model"}
          </Button>
        </>
      }
    >
      <form id={formId} className="mdialog" onSubmit={save} noValidate>
        {errors.form && (
          <div className="mcard-alert" role="alert">
            <Icon name="alertTriangle" size={15} />
            <span>{errors.form}</span>
          </div>
        )}

        <div className="field">
          <span className="field-label" id={`${formId}-where`}>
            Where it runs
          </span>
          <div className="where-cards" role="radiogroup" aria-labelledby={`${formId}-where`}>
            {(
              [
                ["cloud", "sparkles", "Cloud provider", "Anthropic, OpenAI, Google Gemini or Azure OpenAI, with your API key."],
                ["self_hosted", "monitor", "Your own server", "vLLM, Ollama, LM Studio or any OpenAI-compatible server."],
              ] as const
            ).map(([value, icon, title, text]) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={location === value}
                className={classNames("where-card", location === value && "on")}
                onClick={() => chooseLocation(value)}
                disabled={busy !== null}
              >
                <span className="where-card-head">
                  <Icon name={icon} size={16} />
                  {title}
                  {location === value && <Icon name="check" size={14} className="where-card-check" />}
                </span>
                <span className="where-card-text">{text}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="mdialog-grid">
          {!selfHosted && (
            <ProviderSelect providers={cloudProviders} value={provider} onChange={chooseProvider} disabled={busy !== null} />
          )}

          {option.needsUrl && (
            <label className={classNames("field", errors.url && "field-invalid", selfHosted && "mdialog-wide")}>
              <span className="field-label">{selfHosted ? "Server URL" : "Endpoint"}</span>
              <input
                className="mono"
                type="url"
                spellCheck={false}
                autoComplete="off"
                placeholder={selfHosted ? "http://192.168.0.100:8001/v1" : "https://<resource>.openai.azure.com"}
                value={baseUrl}
                disabled={busy !== null}
                aria-invalid={errors.url ? true : undefined}
                onChange={(e) => edit(setBaseUrl, "url")(e.target.value)}
              />
              <span className={errors.url ? "field-error" : "field-hint"} role={errors.url ? "alert" : undefined}>
                {errors.url ??
                  (selfHosted
                    ? preset && sameUrl(baseUrl, preset.base_url)
                      ? "The model server set up for this app (VLLM_BASE_URL). The backend must be able to reach it."
                      : "The OpenAI-compatible base URL. The backend must be able to reach it."
                    : "Shown under Keys and Endpoint in the Azure portal.")}
              </span>
            </label>
          )}

          <label className={classNames("field", errors.model && "field-invalid")}>
            <span className="field-label">{option.modelLabel}</span>
            <select
              value={chosen ? model : ""}
              disabled={busy !== null || options.length === 0}
              aria-invalid={errors.model ? true : undefined}
              onChange={(e) => edit(setModel, "model")(e.target.value)}
            >
              {options.length === 0 && <option value="">No models listed</option>}
              {!chosen && options.length > 0 && <option value="">Choose a model</option>}
              {options.map((m) => (
                <option key={m.model} value={m.model}>
                  {m.label}
                  {m.label !== m.model ? ` (${m.model})` : ""}
                </option>
              ))}
            </select>
            <span className={errors.model ? "field-error" : "field-hint"} role={errors.model ? "alert" : undefined}>
              {errors.model ??
                (options.length === 0
                  ? `No ${option.modelLabel.toLowerCase()} is listed for ${option.label} yet. Ask your administrator to add one.`
                  : chosen?.description || "Models are managed by your administrator.")}
            </span>
          </label>

          {provider === "azure_openai" && (
            <label className={classNames("field", errors.version && "field-invalid")}>
              <span className="field-label">API version</span>
              <input
                className="mono"
                spellCheck={false}
                placeholder="2024-10-21"
                value={apiVersion}
                disabled={busy !== null}
                onChange={(e) => edit(setApiVersion, "version")(e.target.value)}
              />
              <span className={errors.version ? "field-error" : "field-hint"}>{errors.version ?? "Leave empty for 2024-10-21."}</span>
            </label>
          )}

          <div className="mdialog-wide">
            <SecureApiKeyInput
              value={apiKey}
              onChange={edit(setApiKey, "key")}
              savedHint={keptKey}
              placeholder={keyPlaceholder}
              error={errors.key}
              disabled={busy !== null}
            />
            {selfHosted && !keptKey && !errors.key && (
              <span className="field-hint">
                Optional.{" "}
                {serverKey
                  ? "Empty: the key set on the server (VLLM_API_KEY) is used."
                  : "Only if your server was started with an API key."}
              </span>
            )}
          </div>

          <label className={classNames("field mdialog-wide", errors.name && "field-invalid")}>
            <span className="field-label">Name in the vault</span>
            <input
              value={shownName}
              maxLength={MAX_NAME_LENGTH}
              placeholder="e.g. Claude for migrations"
              disabled={busy !== null}
              aria-invalid={errors.name ? true : undefined}
              onChange={(e) => {
                setNameEdited(true);
                edit(setName, "name")(e.target.value);
              }}
            />
            <span className={errors.name ? "field-error" : "field-hint"} role={errors.name ? "alert" : undefined}>
              {errors.name ?? "Shown when you pick the primary and fallback model."}
            </span>
          </label>
        </div>

        {(busy === "test" || test) && (
          <div className="mcard-connection" role="status">
            {busy === "test" ? (
              <span className="conn conn-info">
                <Icon name="loader" size={14} className="spin" /> Testing connection…
              </span>
            ) : test?.ok ? (
              <span className="conn conn-ok">
                <Icon name="checkCircle" size={14} /> {test.message || "Connection works"}
              </span>
            ) : (
              <div className="mcard-connection-state">
                <span className="conn conn-bad">
                  <Icon name="xCircle" size={14} /> Connection failed
                </span>
                <span className="conn-message">{test?.message}</span>
              </div>
            )}
          </div>
        )}
      </form>
    </Modal>
  );
}

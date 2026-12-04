import { useEffect, useState, type FormEvent } from "react";
import Button from "../../../components/ui/Button";
import Icon from "../../../components/ui/Icon";
import { aiProviderOptions, type AiProviderOption } from "../../../config/aiModelSourceOptions";
import { useToast } from "../../../context/ToastContext";
import { classNames } from "../../../utils/classNames";
import { formatDateTime } from "../../../utils/formatters";
import { settingsApi } from "../api/settingsApi";
import type { ModelConfig, ModelSlot, ModelTestResult } from "../types/settingsTypes";
import ConfigurationStatus, { type ConfigState } from "./ConfigurationStatus";
import ModelCombobox from "./ModelCombobox";
import ProviderSelect from "./ProviderSelect";
import SecureApiKeyInput from "./SecureApiKeyInput";

const MODEL_RE = /^[A-Za-z0-9._\-/:]{1,120}$/; // backend MODEL_NAME
const MAX_KEY_LENGTH = 512; // backend ModelConfigIn.api_key

/** UI copy per slot. The API keeps the slot names "primary" and "secondary". */
export const SLOT_COPY: Record<ModelSlot, { title: string; subtitle: string; text: string; icon: "cpu" | "shield"; defaultModel: number }> = {
  primary: {
    title: "Primary model",
    subtitle: "Default execution model",
    text: "Handles the migration pipeline's agent tasks.",
    icon: "cpu",
    defaultModel: 0,
  },
  secondary: {
    title: "Fallback model",
    subtitle: "Optional backup model",
    text: "Used when the primary model fails or reaches its quota. Can be the same model with another API key.",
    icon: "shield",
    defaultModel: 1,
  },
};

type Busy = "save" | "test" | "remove" | null;

export default function ModelConfigurationCard({
  slot,
  config,
  onChange,
}: {
  slot: ModelSlot;
  config: ModelConfig | null;
  onChange: (config: ModelConfig | null) => void;
}) {
  const copy = SLOT_COPY[slot];
  const { showToast } = useToast();
  const initialProvider = (aiProviderOptions.find((p) => p.id === config?.provider) ?? aiProviderOptions[0]).id;
  const [provider, setProvider] = useState<AiProviderOption["id"]>(initialProvider);
  const providerOption = aiProviderOptions.find((p) => p.id === provider) ?? aiProviderOptions[0];
  const defaultModel = providerOption.models[copy.defaultModel]?.id ?? providerOption.models[0]?.id ?? "";

  const [model, setModel] = useState(config?.model ?? defaultModel);
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState<Busy>(null);
  const [saveFailed, setSaveFailed] = useState(false);
  const [errors, setErrors] = useState<{ model?: string; key?: string; form?: string }>({});
  const [test, setTest] = useState<ModelTestResult | null>(null);

  useEffect(() => setModel(config?.model ?? defaultModel), [config?.model, defaultModel]);

  const dirty = !config || model.trim() !== config.model || provider !== config.provider || apiKey.trim() !== "";
  const state: ConfigState = busy === "save" ? "saving" : saveFailed ? "save_failed" : config ? "configured" : "not_configured";

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const found: typeof errors = {};
    if (!MODEL_RE.test(model.trim())) found.model = "Enter a valid model id: letters, digits and . _ - / : only.";
    // An empty key field keeps the saved key (the server ignores it); a new slot needs one.
    if (!config && !apiKey.trim()) found.key = "Enter the API key for this model.";
    else if (apiKey.trim().length > MAX_KEY_LENGTH) found.key = `The key is longer than ${MAX_KEY_LENGTH} characters.`;
    setErrors(found);
    if (Object.keys(found).length) return;

    setBusy("save");
    setSaveFailed(false);
    setTest(null);
    try {
      const saved = await settingsApi.saveModel(slot, {
        provider,
        model: model.trim(),
        ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      });
      setApiKey(""); // never keep the key in the page after saving
      onChange(saved);
      showToast(`${copy.title} saved`, "success");
    } catch (err) {
      setSaveFailed(true);
      setErrors({ form: (err as Error).message });
    } finally {
      setBusy(null);
    }
  };

  const runTest = async () => {
    setBusy("test");
    setTest(null);
    try {
      const result = await settingsApi.testModel(slot);
      setTest(result);
      if (result.ok) onChange((await settingsApi.models())[slot]);
    } catch (err) {
      setTest({ ok: false, message: (err as Error).message });
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    setBusy("remove");
    try {
      await settingsApi.removeModel(slot);
      setApiKey("");
      setTest(null);
      setErrors({});
      setSaveFailed(false);
      onChange(null);
      showToast(`${copy.title} removed`, "success");
    } catch (err) {
      setErrors({ form: (err as Error).message });
    } finally {
      setBusy(null);
    }
  };

  const titleId = `model-card-${slot}`;

  return (
    <form className="mcard" onSubmit={save} noValidate aria-labelledby={titleId}>
      <header className="mcard-head">
        <span className={classNames("mcard-icon", `mcard-icon-${slot}`)} aria-hidden>
          <Icon name={copy.icon} size={18} />
        </span>
        <div className="mcard-title">
          <h3 id={titleId}>
            {copy.title}
            {slot === "secondary" && <span className="mcard-optional">Optional</span>}
          </h3>
          <span>{copy.subtitle}</span>
        </div>
        <ConfigurationStatus state={state} />
      </header>

      <p className="mcard-text">{copy.text}</p>

      {errors.form && (
        <div className="mcard-alert" role="alert">
          <Icon name="alertTriangle" size={15} />
          <span>{errors.form}</span>
        </div>
      )}

      <div className="mcard-fields">
        <ProviderSelect providers={aiProviderOptions} value={provider} onChange={setProvider} disabled={busy !== null} />
        <ModelCombobox
          value={model}
          onChange={(v) => {
            setModel(v);
            if (errors.model) setErrors((x) => ({ ...x, model: undefined }));
          }}
          options={providerOption.models}
          error={errors.model}
          disabled={busy !== null}
        />
        <div className="mcard-field-wide">
          <SecureApiKeyInput
            value={apiKey}
            onChange={(v) => {
              setApiKey(v);
              if (errors.key) setErrors((x) => ({ ...x, key: undefined }));
            }}
            savedHint={config?.api_key_hint ?? null}
            placeholder={providerOption.keyPlaceholder}
            error={errors.key}
            disabled={busy !== null}
          />
        </div>
      </div>

      {config && (
        <div className="mcard-connection">
          <div className="mcard-connection-state">
            {busy === "test" ? (
              <span className="conn conn-info">
                <Icon name="loader" size={14} className="spin" /> Testing connection…
              </span>
            ) : test && !test.ok ? (
              <span className="conn conn-bad">
                <Icon name="xCircle" size={14} /> Connection failed
              </span>
            ) : config.verified_at ? (
              <span className="conn conn-ok" title={test?.message}>
                <Icon name="checkCircle" size={14} /> Connection verified {formatDateTime(config.verified_at)}
              </span>
            ) : (
              <span className="conn conn-neutral">
                <Icon name="circle" size={14} /> Connection not tested
              </span>
            )}
            {test && !test.ok && <span className="conn-message">{test.message}</span>}
          </div>
          <Button
            type="button"
            icon="refresh"
            onClick={runTest}
            disabled={busy !== null || dirty}
            title={dirty ? "Save your changes before testing" : "Send a short request with the saved key"}
          >
            Test connection
          </Button>
        </div>
      )}

      <footer className="mcard-foot">
        <div className="mcard-foot-meta">
          {config && (
            <>
              <span>Updated {formatDateTime(config.updated_at)}</span>
              <button type="button" className="link-btn link-danger" onClick={remove} disabled={busy !== null}>
                {busy === "remove" ? "Removing…" : "Remove"}
              </button>
            </>
          )}
        </div>
        <Button variant="primary" type="submit" disabled={busy !== null || !dirty}>
          {busy === "save" ? "Saving…" : "Save configuration"}
        </Button>
      </footer>
    </form>
  );
}

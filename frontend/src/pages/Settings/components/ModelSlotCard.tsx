import { useEffect, useState } from "react";
import Button from "../../../components/ui/Button";
import Card from "../../../components/ui/Card";
import { Alert } from "../../../components/ui/FeedbackStates";
import { TextField } from "../../../components/ui/FormFields";
import StatusBadge from "../../../components/ui/StatusBadge";
import { aiModelSourceOptions } from "../../../config/aiModelSourceOptions";
import { useToast } from "../../../context/ToastContext";
import { formatDateTime } from "../../../utils/formatters";
import { settingsApi } from "../api/settingsApi";
import type { ModelConfig, ModelSlot, ModelTestResult } from "../types/settingsTypes";

const MODEL_RE = /^[A-Za-z0-9._\-/:]{1,120}$/;
const COPY: Record<ModelSlot, { title: string; text: string; defaultModel: string }> = {
  primary: {
    title: "Primary model",
    text: "Runs every agent step of the pipeline.",
    defaultModel: aiModelSourceOptions[0].id,
  },
  secondary: {
    title: "Secondary model",
    text: "Optional. Takes over when the primary hits its quota or fails (can be the same model with another key).",
    defaultModel: aiModelSourceOptions[1].id,
  },
};

export default function ModelSlotCard({
  slot,
  config,
  onChange,
}: {
  slot: ModelSlot;
  config: ModelConfig | null;
  onChange: (config: ModelConfig | null) => void;
}) {
  const { showToast } = useToast();
  const [model, setModel] = useState(config?.model ?? COPY[slot].defaultModel);
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState<"save" | "test" | "remove" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [test, setTest] = useState<ModelTestResult | null>(null);

  useEffect(() => setModel(config?.model ?? COPY[slot].defaultModel), [config?.model, slot]);

  const dirty = !config || model.trim() !== config.model || apiKey.trim() !== "";

  const save = async () => {
    if (!MODEL_RE.test(model.trim())) return setError("Enter a valid model id, e.g. gemini-2.5-pro");
    if (!config && !apiKey.trim()) return setError("Enter the API key for this model");
    setBusy("save");
    setError(null);
    setTest(null);
    try {
      const saved = await settingsApi.saveModel(slot, {
        provider: "gemini",
        model: model.trim(),
        ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      });
      setApiKey(""); // never keep the key in the page after saving
      onChange(saved);
      showToast(`${COPY[slot].title} saved`, "success");
    } catch (e) {
      setError((e as Error).message);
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
    } catch (e) {
      setTest({ ok: false, message: (e as Error).message });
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
      onChange(null);
      showToast(`${COPY[slot].title} removed`, "success");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <Card
      title={COPY[slot].title}
      actions={
        config ? (
          config.verified_at ? (
            <StatusBadge small tone="ok" label="Tested" />
          ) : (
            <StatusBadge small tone="neutral" label="Not tested" />
          )
        ) : (
          <StatusBadge small tone="warn" label="Not configured" />
        )
      }
    >
      <p className="muted small card-intro">{COPY[slot].text}</p>
      {error && <Alert>{error}</Alert>}
      <div className="form-stack">
        <label className="field">
          <span className="field-label">Provider</span>
          <select value="gemini" disabled>
            <option value="gemini">Google Gemini</option>
          </select>
        </label>
        <TextField
          label="Model"
          list={`models-${slot}`}
          value={model}
          onChange={(e) => setModel(e.target.value)}
          hint="Pick a suggestion or type any Gemini model id."
        />
        <datalist id={`models-${slot}`}>
          {aiModelSourceOptions.map((m) => (
            <option key={m.id} value={m.id}>
              {`${m.label} — ${m.hint}`}
            </option>
          ))}
        </datalist>
        <TextField
          label="API key"
          type="password"
          autoComplete="off"
          spellCheck={false}
          placeholder={config ? `Saved (${config.api_key_hint}). Leave empty to keep it.` : "Paste your Gemini API key"}
          value={apiKey}
          onChange={(e) => setApiKey(e.target.value)}
          hint="Stored encrypted. It is never shown again and never written to logs or reports."
        />
      </div>
      {test && (
        <Alert tone={test.ok ? "info" : "error"} title={test.ok ? "Connection works" : "Check failed"}>
          {test.message}
        </Alert>
      )}
      <div className="card-footer">
        <span className="muted small">{config ? `Updated ${formatDateTime(config.updated_at)}` : ""}</span>
        <div className="page-actions">
          {config && (
            <Button variant="ghost" icon="trash" onClick={remove} disabled={busy !== null}>
              Remove
            </Button>
          )}
          {config && (
            <Button icon="check" onClick={runTest} disabled={busy !== null || dirty}>
              {busy === "test" ? "Testing…" : "Test"}
            </Button>
          )}
          <Button variant="primary" icon="key" onClick={save} disabled={busy !== null || !dirty}>
            {busy === "save" ? "Saving…" : "Save"}
          </Button>
        </div>
      </div>
    </Card>
  );
}

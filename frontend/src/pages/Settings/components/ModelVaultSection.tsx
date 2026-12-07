import { useEffect, useState } from "react";
import Button from "../../../components/ui/Button";
import Icon from "../../../components/ui/Icon";
import { providerOption } from "../../../config/aiModelSourceOptions";
import { useToast } from "../../../context/ToastContext";
import { classNames } from "../../../utils/classNames";
import { formatDateTime } from "../../../utils/formatters";
import { settingsApi, slotsOf } from "../api/settingsApi";
import type { CatalogModel, ModelEntry, ModelTestResult, ModelVault } from "../types/settingsTypes";
import ModelDialog from "./ModelDialog";
import ModelExecutionFlow from "./ModelExecutionFlow";
import ProviderLogo from "./ProviderLogo";

function hostOf(url: string | null) {
  if (!url) return "";
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

/** Settings → AI Models: every model the user added, and which ones runs use as primary and fallback. */
export default function ModelVaultSection({ vault, onChange }: { vault: ModelVault; onChange: (v: ModelVault) => void }) {
  const { showToast } = useToast();
  const [dialog, setDialog] = useState<{ entry: ModelEntry | null } | null>(null);
  const [busy, setBusy] = useState<string | null>(null); // "<id>:test" | "<id>:remove" | "roles"
  const [tests, setTests] = useState<Record<string, ModelTestResult>>({});
  const [catalog, setCatalog] = useState<CatalogModel[]>([]);

  // The models users may choose from (managed by the admin API, read-only here).
  useEffect(() => {
    settingsApi
      .catalog()
      .then(setCatalog)
      .catch((e: Error) => showToast(`Could not load the model list: ${e.message}`, "error"));
  }, [showToast]);

  const reload = async () => onChange(await settingsApi.models());

  const setRoles = async (primary_id: string | null, fallback_id: string | null) => {
    if (primary_id && primary_id === fallback_id) fallback_id = null; // one model cannot be both
    setBusy("roles");
    try {
      onChange(await settingsApi.setRoles({ primary_id, fallback_id }));
      showToast("Model roles saved", "success");
    } catch (err) {
      showToast((err as Error).message, "error");
    } finally {
      setBusy(null);
    }
  };

  const test = async (m: ModelEntry) => {
    setBusy(`${m.id}:test`);
    setTests(({ [m.id]: _, ...rest }) => rest);
    try {
      const result = await settingsApi.testModel(m.id);
      setTests((t) => ({ ...t, [m.id]: result }));
      if (result.ok) await reload();
    } catch (err) {
      setTests((t) => ({ ...t, [m.id]: { ok: false, message: (err as Error).message } }));
    } finally {
      setBusy(null);
    }
  };

  const remove = async (m: ModelEntry) => {
    const role = m.role ? ` It is your ${m.role} model; runs can't use it after this.` : "";
    if (!window.confirm(`Remove "${m.name}" from the vault?${role}`)) return;
    setBusy(`${m.id}:remove`);
    try {
      await settingsApi.removeModel(m.id);
      await reload();
      showToast(`${m.name} removed`, "success");
    } catch (err) {
      showToast((err as Error).message, "error");
    } finally {
      setBusy(null);
    }
  };

  const saved = async (entry: ModelEntry) => {
    const editing = dialog?.entry;
    setDialog(null);
    setTests(({ [entry.id]: _, ...rest }) => rest);
    await reload();
    showToast(editing ? `${entry.name} saved` : `${entry.name} added to the vault`, "success");
  };

  const options = vault.models;
  const slots = slotsOf(vault);

  return (
    <>
      <div className="vault-roles" aria-label="Models used by runs">
        <RoleSelect
          label="Primary model"
          icon="cpu"
          text="Handles every agent call of a run."
          value={vault.primary_id}
          options={options}
          disabled={busy !== null || options.length === 0}
          onChange={(id) => setRoles(id, vault.fallback_id === id ? null : vault.fallback_id)}
        />
        <RoleSelect
          label="Fallback model"
          icon="shield"
          text="Takes over when the primary fails or hits its quota. Optional."
          value={vault.fallback_id}
          options={options.filter((m) => m.id !== vault.primary_id)}
          allowNone
          disabled={busy !== null || options.length < 2}
          onChange={(id) => setRoles(vault.primary_id, id)}
        />
      </div>

      <div className="vault-head">
        <h3>
          Model vault <span className="muted">({options.length})</span>
        </h3>
        <Button variant="primary" icon="plus" onClick={() => setDialog({ entry: null })}>
          Add model
        </Button>
      </div>

      {options.length === 0 ? (
        <div className="vault-empty">
          <Icon name="cpu" size={22} />
          <strong>No models yet</strong>
          <span>
            Add a cloud model (Anthropic, OpenAI, Google Gemini, Azure OpenAI) or your own server
            {vault.self_hosted_preset ? ` (${hostOf(vault.self_hosted_preset.base_url)} is set up on this server)` : ""}. The
            first model you add becomes the primary.
          </span>
          <Button variant="primary" icon="plus" onClick={() => setDialog({ entry: null })}>
            Add model
          </Button>
        </div>
      ) : (
        <ul className="vault-list">
          {options.map((m) => {
            const result = tests[m.id];
            const p = providerOption(m.provider);
            return (
              <li key={m.id} className={classNames("vault-item", m.role && `vault-item-${m.role}`)}>
                <span className="vault-logo" aria-hidden>
                  <ProviderLogo provider={m.provider} size={20} />
                </span>
                <div className="vault-main">
                  <div className="vault-title">
                    <strong>{m.name}</strong>
                    {m.role && <span className={classNames("role-badge", `role-${m.role}`)}>{m.role === "primary" ? "Primary" : "Fallback"}</span>}
                  </div>
                  <div className="vault-meta">
                    <span>{m.location === "self_hosted" ? `Own server · ${hostOf(m.base_url)}` : p.label}</span>
                    <span className="mono">{m.model}</span>
                    <span>
                      {m.api_key_hint ? (
                        <>
                          key <span className="mono">{m.api_key_hint}</span>
                        </>
                      ) : m.uses_server_key ? (
                        "server's key"
                      ) : (
                        "no key"
                      )}
                    </span>
                  </div>
                  <div className="vault-state">
                    {busy === `${m.id}:test` ? (
                      <span className="conn conn-info">
                        <Icon name="loader" size={13} className="spin" /> Testing…
                      </span>
                    ) : result && !result.ok ? (
                      <>
                        <span className="conn conn-bad">
                          <Icon name="xCircle" size={13} /> Connection failed
                        </span>
                        <span className="conn-message">{result.message}</span>
                      </>
                    ) : m.verified_at ? (
                      <span className="conn conn-ok">
                        <Icon name="checkCircle" size={13} /> Tested {formatDateTime(m.verified_at)}
                      </span>
                    ) : (
                      <span className="conn conn-neutral">
                        <Icon name="circle" size={13} /> Not tested
                      </span>
                    )}
                  </div>
                </div>
                <div className="vault-actions">
                  <Button icon="refresh" onClick={() => test(m)} disabled={busy !== null}>
                    Test
                  </Button>
                  <Button onClick={() => setDialog({ entry: m })} disabled={busy !== null}>
                    Edit
                  </Button>
                  <Button variant="ghost" icon="trash" onClick={() => remove(m)} disabled={busy !== null} aria-label={`Remove ${m.name}`} />
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <ModelExecutionFlow slots={slots} />

      <ModelDialog
        open={dialog !== null}
        entry={dialog?.entry ?? null}
        preset={vault.self_hosted_preset}
        catalog={catalog}
        takenNames={options.filter((m) => m.id !== dialog?.entry?.id).map((m) => m.name)}
        onClose={() => setDialog(null)}
        onSaved={saved}
      />
    </>
  );
}

function RoleSelect({
  label,
  icon,
  text,
  value,
  options,
  allowNone,
  disabled,
  onChange,
}: {
  label: string;
  icon: "cpu" | "shield";
  text: string;
  value: string | null;
  options: ModelEntry[];
  allowNone?: boolean;
  disabled?: boolean;
  onChange: (id: string | null) => void;
}) {
  const current = options.find((m) => m.id === value);
  return (
    <label className="vault-role">
      <span className="vault-role-head">
        <span className={classNames("mcard-icon", icon === "shield" && "mcard-icon-secondary")} aria-hidden>
          <Icon name={icon} size={16} />
        </span>
        <span>
          <strong>{label}</strong>
          <span className="muted small">{text}</span>
        </span>
      </span>
      <select value={value ?? ""} disabled={disabled} onChange={(e) => onChange(e.target.value || null)}>
        {(allowNone || !current) && <option value="">{allowNone ? "No fallback" : "Choose a model"}</option>}
        {options.map((m) => (
          <option key={m.id} value={m.id}>
            {m.name} — {providerOption(m.provider).label}
            {m.name === m.model ? "" : ` · ${m.model}`}
          </option>
        ))}
      </select>
    </label>
  );
}

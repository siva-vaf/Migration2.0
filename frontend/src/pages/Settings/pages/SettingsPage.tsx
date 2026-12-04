import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import Button from "../../../components/ui/Button";
import Card from "../../../components/ui/Card";
import { Alert, LoadingState } from "../../../components/ui/FeedbackStates";
import Icon, { type IconName } from "../../../components/ui/Icon";
import { MAX_REPAIR_ITERATIONS } from "../../../config/aiModelSourceOptions";
import { useTheme, type ThemePreference } from "../../../context/ThemeContext";
import { useToast } from "../../../context/ToastContext";
import { useEditorPreferencesStore } from "../../../store/editorPreferencesStore";
import { classNames } from "../../../utils/classNames";
import { settingsApi } from "../api/settingsApi";
import ModelSlotCard from "../components/ModelSlotCard";
import type { ModelSlots, Preferences } from "../types/settingsTypes";

type Tab = "models" | "appearance" | "editor";
const TABS: { key: Tab; label: string; icon: IconName }[] = [
  { key: "models", label: "Models", icon: "sparkles" },
  { key: "appearance", label: "Appearance", icon: "sun" },
  { key: "editor", label: "Editor & runs", icon: "code" },
];
const THEMES: { value: ThemePreference; label: string; icon: IconName }[] = [
  { value: "light", label: "Light", icon: "sun" },
  { value: "dark", label: "Dark", icon: "moon" },
  { value: "system", label: "System", icon: "monitor" },
];

export default function SettingsPage() {
  const [search, setSearch] = useSearchParams();
  const tab = (search.get("tab") as Tab | null) ?? "models";
  const { showToast } = useToast();
  const { preference, setPreference } = useTheme();
  const editor = useEditorPreferencesStore();
  const [slots, setSlots] = useState<ModelSlots | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    settingsApi.models().then(setSlots).catch((e: Error) => setError(e.message));
    settingsApi.preferences().then(setPrefs).catch((e: Error) => setError(e.message));
  }, []);

  const savePrefs = async (next: Preferences) => {
    setPrefs(next);
    setSaving(true);
    try {
      const saved = await settingsApi.savePreferences(next);
      editor.setEditor({
        fontSize: saved.editor_font_size,
        wordWrap: saved.editor_word_wrap,
        defaultRepairIterations: saved.default_max_repair_iterations,
      });
      return true;
    } catch (e) {
      showToast((e as Error).message, "error");
      return false;
    } finally {
      setSaving(false);
    }
  };

  const chooseTheme = (theme: ThemePreference) => {
    setPreference(theme);
    if (prefs) savePrefs({ ...prefs, theme });
  };

  return (
    <div className="page page-narrow">
      <div className="page-head">
        <div>
          <h1>Settings</h1>
          <p className="muted">Models used by the migration pipeline, and how the workbench looks.</p>
        </div>
      </div>

      <nav className="tabs" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            className={classNames("tab", tab === t.key && "on")}
            onClick={() => setSearch({ tab: t.key }, { replace: true })}
          >
            <Icon name={t.icon} />
            {t.label}
          </button>
        ))}
      </nav>

      {error && <Alert>{error}</Alert>}

      {tab === "models" &&
        (slots ? (
          <>
            <ModelSlotCard slot="primary" config={slots.primary} onChange={(c) => setSlots((s) => s && { ...s, primary: c })} />
            <ModelSlotCard
              slot="secondary"
              config={slots.secondary}
              onChange={(c) => setSlots((s) => s && { ...s, secondary: c })}
            />
          </>
        ) : (
          <LoadingState />
        ))}

      {tab === "appearance" && (
        <Card title="Theme">
          <div className="theme-cards">
            {THEMES.map((t) => (
              <button
                key={t.value}
                className={classNames("theme-card", `theme-card-${t.value}`, preference === t.value && "on")}
                onClick={() => chooseTheme(t.value)}
                aria-pressed={preference === t.value}
              >
                <span className="theme-card-preview">
                  <span />
                  <span />
                  <span />
                </span>
                <span className="theme-card-label">
                  <Icon name={t.icon} />
                  {t.label}
                </span>
              </button>
            ))}
          </div>
        </Card>
      )}

      {tab === "editor" &&
        (prefs ? (
          <EditorSettings prefs={prefs} saving={saving} onSave={savePrefs} onSaved={() => showToast("Preferences saved", "success")} />
        ) : (
          <LoadingState />
        ))}
    </div>
  );
}

function EditorSettings({
  prefs,
  saving,
  onSave,
  onSaved,
}: {
  prefs: Preferences;
  saving: boolean;
  onSave: (p: Preferences) => Promise<boolean>;
  onSaved: () => void;
}) {
  const [draft, setDraft] = useState(prefs);
  const dirty = JSON.stringify(draft) !== JSON.stringify(prefs);

  return (
    <Card title="Code viewer and runs">
      <div className="form-stack">
        <label className="field">
          <span className="field-label">Font size: {draft.editor_font_size}px</span>
          <input
            type="range"
            min={10}
            max={22}
            value={draft.editor_font_size}
            onChange={(e) => setDraft({ ...draft, editor_font_size: Number(e.target.value) })}
          />
        </label>
        <label className="switch-row">
          <input
            type="checkbox"
            checked={draft.editor_word_wrap}
            onChange={(e) => setDraft({ ...draft, editor_word_wrap: e.target.checked })}
          />
          <span>
            <strong>Wrap long lines</strong>
            <span className="muted small">In the code viewer and the diff.</span>
          </span>
        </label>
        <label className="field field-inline">
          <span className="field-label">Default repair rounds</span>
          <input
            type="number"
            min={0}
            max={MAX_REPAIR_ITERATIONS}
            value={draft.default_max_repair_iterations}
            onChange={(e) =>
              setDraft({
                ...draft,
                default_max_repair_iterations: Math.max(0, Math.min(MAX_REPAIR_ITERATIONS, Number(e.target.value) || 0)),
              })
            }
          />
          <span className="field-hint">Pre-filled when you start a run.</span>
        </label>
        <div className="code code-sample" style={{ fontSize: draft.editor_font_size, whiteSpace: draft.editor_word_wrap ? "pre-wrap" : "pre" }}>
          {"@app.get(\"/customers/{customer_id}\")\nasync def get_customer(customer_id: int, db: Session = Depends(get_db)) -> CustomerOut:"}
        </div>
      </div>
      <div className="card-footer">
        <span />
        <Button variant="primary" disabled={!dirty || saving} onClick={async () => (await onSave(draft)) && onSaved()}>
          {saving ? "Saving…" : "Save"}
        </Button>
      </div>
    </Card>
  );
}

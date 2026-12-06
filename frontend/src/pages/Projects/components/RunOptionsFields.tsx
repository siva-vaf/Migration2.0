// Model slot choice (primary / fallback from Settings), fallback switch and repair rounds.
import { Link } from "react-router-dom";
import { Alert } from "../../../components/ui/FeedbackStates";
import Icon from "../../../components/ui/Icon";
import { MAX_REPAIR_ITERATIONS, providerOption } from "../../../config/aiModelSourceOptions";
import { routePaths } from "../../../routes/routePaths";
import { classNames } from "../../../utils/classNames";
import { formatDateTime } from "../../../utils/formatters";
import type { ModelSlot, ModelSlots } from "../../Settings/types/settingsTypes";
import type { StartRunOptions } from "../types/projectTypes";

const SLOT_LABEL: Record<ModelSlot, string> = { primary: "Primary model", secondary: "Fallback model" };

export default function RunOptionsFields({
  slots,
  value,
  onChange,
}: {
  slots: ModelSlots;
  value: StartRunOptions;
  onChange: (value: StartRunOptions) => void;
}) {
  const configured = (["primary", "secondary"] as const).filter((s) => slots[s]);
  if (configured.length === 0) {
    return (
      <Alert tone="warn" title="No model configured">
        Add a model and choose your primary model in{" "}
        <Link to={`${routePaths.settings}?tab=models`}>Settings → AI Models</Link> first. Keys are stored encrypted and used
        only while a migration runs.
      </Alert>
    );
  }
  const other = value.model_slot === "primary" ? slots.secondary : slots.primary;

  return (
    <div className="run-options">
      <div className="slot-cards" role="radiogroup" aria-label="Model">
        {(["primary", "secondary"] as const).map((slot) => {
          const cfg = slots[slot];
          return (
            <button
              type="button"
              key={slot}
              role="radio"
              aria-checked={value.model_slot === slot}
              disabled={!cfg}
              className={classNames("slot-card", value.model_slot === slot && "on")}
              onClick={() => cfg && onChange({ ...value, model_slot: slot })}
            >
              <span className="slot-card-head">
                <Icon name="sparkles" />
                {SLOT_LABEL[slot]}
                {value.model_slot === slot && <Icon name="check" className="slot-card-check" />}
              </span>
              {cfg ? (
                <>
                  <span className="slot-card-name">{cfg.name}</span>
                  <span className="mono small">{cfg.model}</span>
                  <span className="muted small">
                    {cfg.location === "self_hosted" ? "Own server" : providerOption(cfg.provider).label}
                    {cfg.api_key_hint ? ` · key ${cfg.api_key_hint}` : ""}
                    {cfg.verified_at ? ` · tested ${formatDateTime(cfg.verified_at)}` : " · not tested"}
                  </span>
                </>
              ) : (
                <span className="muted small">Not configured</span>
              )}
            </button>
          );
        })}
      </div>

      <label className={classNames("switch-row", !other && "disabled")}>
        <input
          type="checkbox"
          checked={!!other && value.use_fallback}
          disabled={!other}
          onChange={(e) => onChange({ ...value, use_fallback: e.target.checked })}
        />
        <span>
          <strong>Fall back automatically</strong>
          <span className="muted small">
            {other
              ? `If ${slots[value.model_slot]?.name} hits its quota or fails, continue with ${other.name}.`
              : "Choose a fallback model in Settings → AI Models to enable this."}
          </span>
        </span>
      </label>

      <label className="field field-inline">
        <span className="field-label">Repair rounds</span>
        <input
          type="number"
          min={0}
          max={MAX_REPAIR_ITERATIONS}
          value={value.max_repair_iterations ?? ""}
          onChange={(e) =>
            onChange({ ...value, max_repair_iterations: e.target.value === "" ? null : Number(e.target.value) })
          }
        />
        <span className="field-hint">How many times the pipeline may fix failing tests (0–{MAX_REPAIR_ITERATIONS}).</span>
      </label>
    </div>
  );
}

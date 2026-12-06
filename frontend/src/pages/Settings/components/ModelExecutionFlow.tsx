import Icon from "../../../components/ui/Icon";
import { classNames } from "../../../utils/classNames";
import type { ModelSlots } from "../types/settingsTypes";

function Node({ label, detail, tone, muted }: { label: string; detail?: string; tone?: "primary" | "fallback"; muted?: boolean }) {
  return (
    <span className={classNames("flow-node", tone && `flow-node-${tone}`, muted && "flow-node-muted")}>
      <span className="flow-node-label">{label}</span>
      {detail && <span className="flow-node-detail mono">{detail}</span>}
    </span>
  );
}

const Arrow = ({ label }: { label?: string }) => (
  <span className="flow-arrow" aria-hidden>
    {label && <span className="flow-arrow-label">{label}</span>}
    <Icon name="arrowRight" size={14} />
  </span>
);

/**
 * How runs use the two models, as implemented in app/llm/fallback.py and workbench/launcher.py.
 * Static: it shows configuration, not live activity.
 */
export default function ModelExecutionFlow({ slots }: { slots: ModelSlots }) {
  const name = (m: ModelSlots["primary"]) => m && `${m.name}${m.name === m.model ? "" : ` · ${m.model}`}`;
  const primary = name(slots.primary);
  const fallback = name(slots.secondary);
  return (
    <section className="mflow" aria-labelledby="mflow-title">
      <h3 id="mflow-title">How runs use these models</h3>
      <div className="mflow-rows">
        <div className="mflow-row" aria-label="Normal execution">
          <span className="mflow-tag">Every call</span>
          <Node label="Migration pipeline" />
          <Arrow />
          <Node label="Primary model" detail={primary ?? "not configured"} tone="primary" muted={!primary} />
          <Arrow />
          <Node label="Pipeline response" />
        </div>
        <div className="mflow-row" aria-label="Fallback execution">
          <span className="mflow-tag">On model error</span>
          <Node label="Primary model" tone="primary" muted={!primary} />
          <Arrow label="fails" />
          <Node label="Fallback model" detail={fallback ?? "not configured"} tone="fallback" muted={!fallback} />
          <Arrow />
          <Node label="Pipeline response" />
        </div>
      </div>
      <ul className="mflow-notes">
        <li>
          <Icon name="info" size={13} />
          Switches on quota or rate limits, server or network errors that outlast the retries, or an unknown model. The
          fallback then handles the rest of that run.
        </li>
        <li>
          <Icon name="info" size={13} />
          Needs a fallback model chosen above and “Fall back automatically” switched on when the run starts. Invalid model
          output and the token budget never trigger a switch.
        </li>
      </ul>
    </section>
  );
}

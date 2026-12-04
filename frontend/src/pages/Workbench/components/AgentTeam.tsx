import { useEffect, useMemo, useRef, useState } from "react";
import { EmptyState } from "../../../components/ui/FeedbackStates";
import Icon from "../../../components/ui/Icon";
import { classNames } from "../../../utils/classNames";
import { formatTime } from "../../../utils/formatters";
import type { Run, RunEvent } from "../../Projects/types/projectTypes";
import {
  AI_LABEL,
  buildTeam,
  FAIL_NODE,
  FINISH,
  formatSeconds,
  MAIN_FLOW,
  REPAIR_LOOP,
  STATUS_LABEL,
  type AgentDef,
  type AgentState,
  type AgentStatus,
  type AgentStep,
  type TeamView,
} from "../agentTeam";
import { isRunActive } from "../workbenchPresentation";

type View = "agents" | "flow";

/** Lifecycle lines every node logs; shown as a duration instead. */
const isLifecycle = (ev: RunEvent) => ev.message === "started" || /^finished in [\d.]+s$/.test(ev.message);
const isBusy = (s: AgentStatus) => s === "working" || s === "reworking";

export default function AgentTeam({ run, events }: { run: Run; events: RunEvent[] }) {
  const [view, setView] = useState<View>("agents");
  const team = useMemo(() => buildTeam(run, events), [run, events]);
  const [picked, setPicked] = useState<string | null>(null);
  const busy = team.members.find((m) => isBusy(m.status));
  const lastRan = [...team.steps].reverse().find((s) => s.agent.key !== "job");
  const selected = team.byKey.get(picked ?? busy?.agent.key ?? lastRan?.agent.key ?? "ingest")!;

  return (
    <section className="card agent-team">
      <header className="agent-team-head">
        <div className="agent-tabs" role="tablist">
          <button role="tab" aria-selected={view === "agents"} className={classNames(view === "agents" && "on")} onClick={() => setView("agents")}>
            <Icon name="user" /> Agents
          </button>
          <button role="tab" aria-selected={view === "flow"} className={classNames(view === "flow" && "on")} onClick={() => setView("flow")}>
            <Icon name="list" /> Execution flow
          </button>
        </div>
        <span className="muted small">{events.length} events</span>
      </header>

      <div className="agent-counts">
        <Count label="Agents" value={team.counts.members} />
        <Count label="Completed" value={team.counts.completed} tone="completed" />
        <Count label="Working" value={team.counts.working} tone="working" />
        <Count label="Waiting" value={team.counts.waiting} />
        {team.counts.failed > 0 && <Count label="Failed" value={team.counts.failed} tone="failed" />}
      </div>

      {view === "agents" ? (
        <>
          <AgentGraph team={team} selected={selected.agent.key} onSelect={setPicked} />
          <AgentDetails state={selected} />
        </>
      ) : (
        <ExecutionFlow
          steps={team.steps}
          active={isRunActive(run)}
          onOpen={(key) => {
            setPicked(key);
            setView("agents");
          }}
        />
      )}
    </section>
  );
}

function Count({ label, value, tone }: { label: string; value: number; tone?: AgentStatus }) {
  return (
    <span className="agent-count">
      {label} <strong className={tone && `agent-tone-${tone}`}>{value}</strong>
    </span>
  );
}

/** The real graph: the main flow, the repair loop that returns to build & test, then the finish. */
function AgentGraph({ team, selected, onSelect }: { team: TeamView; selected: string; onSelect: (key: string) => void }) {
  const card = (agent: AgentDef) => (
    <AgentCard key={agent.key} state={team.byKey.get(agent.key)!} selected={selected === agent.key} onSelect={onSelect} />
  );
  const chain = (agents: AgentDef[]) =>
    agents.map((agent, i) => (
      <div key={agent.key} className="agent-chain-item">
        {i > 0 && <span className="agent-arrow" aria-hidden>→</span>}
        {card(agent)}
      </div>
    ));

  return (
    <div className="agent-graph">
      <div className="agent-lane">
        <span className="agent-lane-label">Main flow</span>
        <div className="agent-chain">{chain(MAIN_FLOW)}</div>
      </div>
      <div className="agent-lane">
        <span className="agent-lane-label">
          Repair loop <span className="muted">— runs only when tests fail and budget is left, then back to Build &amp; test</span>
        </span>
        <div className="agent-chain">
          <div className="agent-chain-item">{card(REPAIR_LOOP[0])}</div>
          <div className="agent-chain-item">
            <span className="agent-arrow" aria-hidden>→</span>
            <div className="agent-branch">
              {REPAIR_LOOP.slice(1).map(card)}
            </div>
          </div>
          <div className="agent-chain-item">
            <span className="agent-arrow" aria-hidden>↺</span>
            <span className="agent-loop-back muted small">Build &amp; test again</span>
          </div>
        </div>
      </div>
      <div className="agent-lane">
        <span className="agent-lane-label">Finish</span>
        <div className="agent-chain">
          {chain(FINISH)}
          {team.failRan && <div className="agent-chain-item">{card(FAIL_NODE)}</div>}
        </div>
      </div>
      <Legend />
    </div>
  );
}

export function AgentAvatar({ agent, status, size = "md" }: { agent: AgentDef; status: AgentStatus; size?: "sm" | "md" }) {
  return (
    <span className={classNames("agent-avatar", `agent-avatar-${size}`, `agent-status-${status}`)}>
      <Icon name={agent.icon} size={size === "sm" ? 14 : 22} />
      <span className="agent-avatar-state">
        {status === "completed" && <Icon name="check" size={size === "sm" ? 8 : 11} />}
        {status === "failed" && <Icon name="x" size={size === "sm" ? 8 : 11} />}
        {isBusy(status) && <span className="agent-avatar-spin" />}
      </span>
    </span>
  );
}

function StatusPill({ status }: { status: AgentStatus }) {
  return <span className={classNames("agent-pill", `agent-pill-${status}`)}>{STATUS_LABEL[status]}</span>;
}

function AiTag({ agent }: { agent: AgentDef }) {
  return (
    <span className={classNames("agent-ai", `agent-ai-${agent.ai}`)} title={agent.aiNote}>
      {agent.ai !== "no" && <Icon name="sparkles" size={11} />}
      {AI_LABEL[agent.ai]}
    </span>
  );
}

function AgentCard({ state, selected, onSelect }: { state: AgentState; selected: boolean; onSelect: (key: string) => void }) {
  const { agent, status, steps } = state;
  return (
    <button
      type="button"
      className={classNames("agent-card", selected && "on", `agent-card-${status}`)}
      onClick={() => onSelect(agent.key)}
      title={agent.role}
      aria-pressed={selected}
    >
      <AgentAvatar agent={agent} status={status} />
      <span className="agent-card-name">{agent.name}</span>
      <AiTag agent={agent} />
      <StatusPill status={status} />
      {steps.length > 1 && <span className="agent-card-role">{steps.length} rounds</span>}
    </button>
  );
}

function Legend() {
  const items: AgentStatus[] = ["working", "reworking", "completed", "failed", "waiting", "skipped"];
  return (
    <div className="agent-legend">
      {items.map((s) => (
        <span key={s}>
          <span className={`agent-legend-dot agent-dot-${s}`} />
          {STATUS_LABEL[s]}
        </span>
      ))}
    </div>
  );
}

function AgentDetails({ state }: { state: AgentState }) {
  const { agent, status, steps, seconds } = state;
  const finished = steps.some((st) => st.finishedAt);
  return (
    <div className="agent-details">
      <div className="agent-details-head">
        <AgentAvatar agent={agent} status={status} size="sm" />
        <div>
          <strong>
            {agent.name} <span className="mono muted small">{agent.key}</span>
          </strong>
          <span className="muted small">
            {agent.role}
            {agent.aiNote && ` · ${agent.aiNote}`}
          </span>
        </div>
        <span className="agent-details-meta muted small">
          {steps.length > 0 && `${steps.length} round${steps.length === 1 ? "" : "s"}${finished ? ` · ${formatSeconds(seconds)}` : ""}`}
        </span>
        <StatusPill status={status} />
      </div>
      {steps.length === 0 ? (
        <p className="muted small agent-details-empty">
          {status === "skipped" ? "This step was not needed in this run." : "This step has not started yet."}
        </p>
      ) : (
        steps.map((step) => <StepEvents key={`${step.round}-${step.startedAt}`} step={step} showRound={steps.length > 1} />)
      )}
    </div>
  );
}

function StepEvents({ step, showRound }: { step: AgentStep; showRound: boolean }) {
  const lines = step.events.filter((ev) => !isLifecycle(ev));
  return (
    <div className="agent-step-events">
      {showRound && (
        <div className="agent-step-round">
          Round {step.round} · {formatTime(step.startedAt)} · {step.finishedAt ? formatSeconds(step.seconds) : "running…"}
        </div>
      )}
      {lines.length === 0 ? (
        <div className="event-row">
          <span className="event-time mono">{formatTime(step.startedAt)}</span>
          <span className="event-msg muted">{step.finishedAt ? `Finished in ${formatSeconds(step.seconds)}` : "Working…"}</span>
        </div>
      ) : (
        lines.map((ev) => (
          <div key={ev.id} className={`event-row level-${ev.level}`}>
            <span className="event-time mono">{formatTime(ev.ts)}</span>
            <span className="event-msg">{ev.message}</span>
          </div>
        ))
      )}
    </div>
  );
}

function ExecutionFlow({ steps, active, onOpen }: { steps: AgentStep[]; active: boolean; onOpen: (key: string) => void }) {
  const ref = useRef<HTMLOListElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (el && active) el.scrollTop = el.scrollHeight; // follow the live run
  }, [steps.length, active]);

  if (steps.length === 0)
    return <EmptyState title="Waiting for the first step">The run is queued and will start shortly.</EmptyState>;

  return (
    <ol className="agent-flow" ref={ref}>
      {steps.map((step, i) => {
        const isJob = step.agent.key === "job";
        const status: AgentStatus = step.failed
          ? "failed"
          : step.finishedAt || isJob || !active
            ? "completed"
            : step.round > 1
              ? "reworking"
              : "working";
        const lines = step.events.filter((ev) => !isLifecycle(ev));
        return (
          <li key={i} className={classNames("agent-flow-step", `agent-card-${status}`)}>
            <span className="agent-flow-rail">
              <AgentAvatar agent={step.agent} status={status} size="sm" />
            </span>
            <div className="agent-flow-body">
              <div className="agent-flow-title">
                {isJob ? (
                  <strong>Job</strong>
                ) : (
                  <button type="button" className="link-button" onClick={() => onOpen(step.agent.key)}>
                    {step.agent.name}
                  </button>
                )}
                {step.round > 1 && <span className="muted small">round {step.round}</span>}
                <span className="agent-flow-time muted small mono">
                  {formatTime(step.startedAt)}
                  {step.seconds !== null && ` · ${formatSeconds(step.seconds)}`}
                </span>
                {!isJob && <StatusPill status={status} />}
              </div>
              {lines.map((ev) => (
                <div key={ev.id} className={classNames("agent-flow-line", `level-${ev.level}`)}>
                  {ev.message}
                </div>
              ))}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

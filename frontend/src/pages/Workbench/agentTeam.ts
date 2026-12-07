// The pipeline's real nodes (backend app/graph/build_graph.py), shown with their real names and flow.
// Nothing here is invented: status comes only from the run's events, where every node logs "started"
// and "finished in Xs" around its work, and `ai` records whether the node calls the language model
// (checked against app/graph/nodes.py).
import type { IconName } from "../../components/ui/Icon";
import type { Run, RunEvent } from "../Projects/types/projectTypes";
import { isRunActive } from "./workbenchPresentation";

export type AgentStatus = "working" | "reworking" | "completed" | "failed" | "waiting" | "skipped";

/** "yes": calls the model; "partly": only in the case `aiNote` names; "no": deterministic code only. */
export type AiUse = "yes" | "partly" | "no";

export interface AgentDef {
  key: string;
  name: string;
  role: string;
  icon: IconName;
  ai: AiUse;
  aiNote?: string;
}

const node = (key: string, name: string, icon: IconName, ai: AiUse, role: string, aiNote?: string): AgentDef => ({
  key,
  name,
  icon,
  ai,
  role,
  aiNote,
});

/** Linear part of the graph: ingest → … → build_and_test. */
export const MAIN_FLOW: AgentDef[] = [
  node("ingest", "Ingest", "upload", "partly", "Safely extracts the project ZIP, hashes the files and reads the technical PDF", "AI only to summarise a long document"),
  node("discovery", "Discovery", "search", "yes", "Inventories the project, then the model confirms the stack and the source runbook"),
  node("baseline", "Baseline", "beaker", "no", "Runs the original project's tests on a copy; never fabricates results"),
  node("architecture", "Architecture", "layers", "yes", "Source and target blueprints and risks, guided by the technical document"),
  node("planning", "Planning", "list", "yes", "Task graph and target runbook, normalised deterministically"),
  node("migration", "Migration", "code", "yes", "Runs the plan's tasks level by level, leaf modules first"),
  node("test_generation", "Test generation", "doc", "yes", "Generates target tests when the project has too few test files"),
  node("build_and_test", "Build & test", "play", "partly", "Setup, static check and the target runbook; scores and keeps the best result", "AI only for the contract check of non-Python targets"),
];

/** Runs only when tests fail and the repair budget allows; ends back at build & test. */
export const REPAIR_LOOP: AgentDef[] = [
  node("root_cause", "Root cause", "search", "yes", "Classifies failure groups and detects when repair is going in circles"),
  node("repair", "Repair", "settings", "yes", "Integrity-checked patches for migration defects and wrong generated tests"),
  node("remigrate", "Re-migrate", "refresh", "yes", "One-time re-migration of the files involved, used when repair goes in circles"),
];

export const FINISH: AgentDef[] = [
  node("quality_gate", "Quality gate", "shield", "no", "Deterministic passed / partially verified / failed decision"),
  node("report_and_package", "Report & package", "download", "no", "Writes the reports and builds the result ZIP"),
];

/** Only runs after an unrecoverable error. */
export const FAIL_NODE = node("fail", "Fail", "x", "no", "After an unrecoverable error, still writes a partial report and ZIP");

/** Events that belong to the job itself (e.g. "queued: job created"), not to a node. */
export const JOB: AgentDef = node("job", "Job", "pipeline", "no", "Job queue events");

const ALL_NODES = [...MAIN_FLOW, ...REPAIR_LOOP, ...FINISH, FAIL_NODE];
const NODES_BY_KEY = new Map(ALL_NODES.map((a) => [a.key, a]));

export const agentFor = (phase: string): AgentDef => NODES_BY_KEY.get(phase) ?? JOB;

/** One execution of a node: from its "started" event to "finished in Xs". */
export interface AgentStep {
  agent: AgentDef;
  round: number;
  startedAt: string;
  finishedAt: string | null;
  seconds: number | null;
  failed: boolean;
  events: RunEvent[];
}

export interface AgentState {
  agent: AgentDef;
  status: AgentStatus;
  steps: AgentStep[];
  seconds: number;
}

export interface TeamView {
  members: AgentState[];
  byKey: Map<string, AgentState>;
  steps: AgentStep[];
  failRan: boolean;
  counts: Record<"members" | "completed" | "working" | "waiting" | "failed", number>;
}

const FINISHED = /^finished in ([\d.]+)s$/;

export function buildSteps(events: RunEvent[]): AgentStep[] {
  const steps: AgentStep[] = [];
  const open = new Map<string, AgentStep>();
  const rounds = new Map<string, number>();
  for (const ev of events) {
    const agent = agentFor(ev.phase);
    let step = open.get(agent.key);
    if (!step || ev.message === "started") {
      const round = (rounds.get(agent.key) ?? 0) + 1;
      rounds.set(agent.key, round);
      step = { agent, round, startedAt: ev.ts, finishedAt: null, seconds: null, failed: false, events: [] };
      steps.push(step);
      open.set(agent.key, step);
    }
    step.events.push(ev);
    if (ev.level === "error") step.failed = true;
    const done = FINISHED.exec(ev.message);
    if (done) {
      step.finishedAt = ev.ts;
      step.seconds = Number(done[1]);
      open.delete(agent.key);
    }
  }
  return steps;
}

function nodeStatus(steps: AgentStep[], run: Run): AgentStatus {
  const active = isRunActive(run);
  const last = steps[steps.length - 1];
  if (!last) return active ? "waiting" : "skipped";
  if (last.failed) return "failed";
  if (!last.finishedAt) {
    if (run.status === "paused") return "waiting"; // runs again from its start on resume
    if (active) return steps.length > 1 ? "reworking" : "working";
    return run.status === "failed" ? "failed" : "completed";
  }
  return "completed";
}

export function buildTeam(run: Run, events: RunEvent[]): TeamView {
  const steps = buildSteps(events);
  const states = ALL_NODES.map((agent): AgentState => {
    const own = steps.filter((s) => s.agent.key === agent.key);
    return {
      agent,
      status: nodeStatus(own, run),
      steps: own,
      seconds: own.reduce((sum, s) => sum + (s.seconds ?? 0), 0),
    };
  });
  const failRan = states.some((s) => s.agent.key === "fail" && s.steps.length > 0);
  // The fail node is part of the graph but only counts when it actually ran.
  const members = failRan ? states : states.filter((s) => s.agent.key !== "fail");
  const count = (...statuses: AgentStatus[]) => members.filter((m) => statuses.includes(m.status)).length;
  return {
    members,
    byKey: new Map(states.map((m) => [m.agent.key, m])),
    steps,
    failRan,
    counts: {
      members: members.length,
      completed: count("completed"),
      working: count("working", "reworking"),
      waiting: count("waiting"),
      failed: count("failed"),
    },
  };
}

export const STATUS_LABEL: Record<AgentStatus, string> = {
  working: "Working",
  reworking: "Reworking",
  completed: "Completed",
  failed: "Failed",
  waiting: "Waiting",
  skipped: "Not needed",
};

export const AI_LABEL: Record<AiUse, string> = {
  yes: "AI agent",
  partly: "Tools + AI",
  no: "Deterministic",
};

export function formatSeconds(seconds: number | null): string {
  if (seconds === null) return "–";
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return m < 60 ? `${m}m ${s}s` : `${Math.floor(m / 60)}h ${m % 60}m`;
}

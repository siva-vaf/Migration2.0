import Icon, { type IconName } from "../../../components/ui/Icon";
import { classNames } from "../../../utils/classNames";
import { formatTimeOfDay } from "../../../utils/formatters";
import { humanize } from "../../Migrations/migrationPresentation";
import type { RunSummary } from "../../Projects/types/projectTypes";

interface StatusView {
  tone: "info" | "ok" | "warn" | "bad" | "neutral";
  icon: IconName;
  label: string;
  detail?: string;
}

/** Status of a project's latest run, from the run summary the projects API returns. */
export function statusOf(run: RunSummary | null): StatusView {
  if (!run) return { tone: "neutral", icon: "circle", label: "Not run" };
  if (run.status === "queued") return { tone: "info", icon: "clock", label: "Queued" };
  if (run.status === "paused")
    return {
      tone: "warn",
      icon: "clock",
      label: "Paused",
      detail: run.pause?.available_at ? `model back ${formatTimeOfDay(run.pause.available_at)}` : "waiting for resume",
    };
  if (run.status === "running")
    return { tone: "info", icon: "loader", label: "Running", detail: `${humanize(run.phase || "starting")} · ${run.progress}%` };
  if (run.overall_status === "PASSED") return { tone: "ok", icon: "checkCircle", label: "Passed" };
  if (run.overall_status === "PARTIALLY_VERIFIED") return { tone: "warn", icon: "alertTriangle", label: "Partially verified" };
  if (run.overall_status === "FAILED" || run.status === "failed") return { tone: "bad", icon: "xCircle", label: "Failed" };
  return { tone: "neutral", icon: "checkCircle", label: "Completed" };
}

export default function MigrationStatus({ run }: { run: RunSummary | null }) {
  const s = statusOf(run);
  return (
    <span className={classNames("p-status", `p-status-${s.tone}`)}>
      <Icon name={s.icon} size={14} className={s.icon === "loader" ? "spin" : undefined} />
      <span className="p-status-label">{s.label}</span>
      {s.detail && <span className="p-status-detail">{s.detail}</span>}
    </span>
  );
}

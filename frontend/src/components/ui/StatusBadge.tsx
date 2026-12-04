import type { Tone } from "../../config/phaseAndStatusConfig";
import { classNames } from "../../utils/classNames";

export default function StatusBadge({ tone, label, small }: { tone: Tone; label: string; small?: boolean }) {
  return <span className={classNames("badge", `badge-${tone}`, small && "badge-small")}>{label}</span>;
}

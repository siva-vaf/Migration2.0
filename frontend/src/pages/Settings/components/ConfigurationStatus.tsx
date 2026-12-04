import Icon, { type IconName } from "../../../components/ui/Icon";
import { classNames } from "../../../utils/classNames";

export type ConfigState = "configured" | "not_configured" | "saving" | "save_failed";

const VIEW: Record<ConfigState, { label: string; icon: IconName; tone: string }> = {
  configured: { label: "Configured", icon: "checkCircle", tone: "ok" },
  not_configured: { label: "Not configured", icon: "circle", tone: "neutral" },
  saving: { label: "Saving…", icon: "loader", tone: "info" },
  save_failed: { label: "Save failed", icon: "xCircle", tone: "bad" },
};

/** Whether the slot is stored on the server (model + encrypted key). Says nothing about the connection. */
export default function ConfigurationStatus({ state }: { state: ConfigState }) {
  const v = VIEW[state];
  return (
    <span className={classNames("cfg-status", `cfg-${v.tone}`)} role="status">
      <Icon name={v.icon} size={14} className={state === "saving" ? "spin" : undefined} />
      {v.label}
    </span>
  );
}

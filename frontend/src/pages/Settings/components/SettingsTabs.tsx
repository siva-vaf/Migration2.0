import { useRef, type KeyboardEvent } from "react";
import Icon, { type IconName } from "../../../components/ui/Icon";
import { classNames } from "../../../utils/classNames";

export interface SettingsTab<K extends string> {
  key: K;
  label: string;
  icon: IconName;
}

export const tabId = (key: string) => `settings-tab-${key}`;
export const panelId = (key: string) => `settings-panel-${key}`;

/** Horizontal tabs (no scroll container); Left/Right/Home/End move between them. */
export default function SettingsTabs<K extends string>({
  tabs,
  active,
  onSelect,
}: {
  tabs: SettingsTab<K>[];
  active: K;
  onSelect: (key: K) => void;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  const onKeyDown = (e: KeyboardEvent, i: number) => {
    const last = tabs.length - 1;
    const next = { ArrowRight: i === last ? 0 : i + 1, ArrowLeft: i === 0 ? last : i - 1, Home: 0, End: last }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    refs.current[next]?.focus();
    onSelect(tabs[next].key);
  };

  return (
    <div className="stabs" role="tablist" aria-label="Settings sections">
      {tabs.map((t, i) => (
        <button
          key={t.key}
          ref={(el) => {
            refs.current[i] = el;
          }}
          type="button"
          role="tab"
          id={tabId(t.key)}
          aria-selected={active === t.key}
          aria-controls={panelId(t.key)}
          tabIndex={active === t.key ? 0 : -1}
          className={classNames("stab", active === t.key && "on")}
          onClick={() => onSelect(t.key)}
          onKeyDown={(e) => onKeyDown(e, i)}
        >
          <Icon name={t.icon} size={15} />
          {t.label}
        </button>
      ))}
    </div>
  );
}

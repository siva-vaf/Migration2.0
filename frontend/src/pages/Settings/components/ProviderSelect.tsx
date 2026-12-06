import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import Icon from "../../../components/ui/Icon";
import ProviderLogo from "./ProviderLogo";
import type { AiProviderOption } from "../../../config/aiModelSourceOptions";
import { classNames } from "../../../utils/classNames";

/** A select-only combobox that shows each provider with its logo. */
export default function ProviderSelect({
  providers,
  value,
  onChange,
  disabled,
}: {
  providers: AiProviderOption[];
  value: AiProviderOption["id"];
  onChange: (id: AiProviderOption["id"]) => void;
  disabled?: boolean;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const selected = providers.find((p) => p.id === value) ?? providers[0];

  useEffect(() => {
    if (!open) return;
    setActive(Math.max(0, providers.findIndex((p) => p.id === value)));
    const onDown = (e: MouseEvent) => root.current && !root.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open, providers, value]);

  const choose = (i: number) => {
    onChange(providers[i].id);
    setOpen(false);
  };

  const onKeyDown = (e: KeyboardEvent) => {
    if (!open && ["ArrowDown", "ArrowUp", "Enter", " "].includes(e.key)) {
      e.preventDefault();
      setOpen(true);
    } else if (open && e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => Math.min(providers.length - 1, a + 1));
    } else if (open && e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(0, a - 1));
    } else if (open && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      choose(active);
    } else if (e.key === "Escape" || e.key === "Tab") {
      if (open && e.key === "Escape") e.preventDefault(); // close the list, not the dialog around it
      setOpen(false);
    }
  };

  return (
    <div className="field">
      <span className="field-label" id={`${id}-label`}>
        AI provider
      </span>
      <div className="pselect" ref={root}>
        <button
          type="button"
          role="combobox"
          className="pselect-btn"
          aria-labelledby={`${id}-label`}
          aria-haspopup="listbox"
          aria-expanded={open}
          aria-controls={`${id}-list`}
          aria-activedescendant={open ? `${id}-opt-${active}` : undefined}
          disabled={disabled}
          onClick={() => setOpen((o) => !o)}
          onKeyDown={onKeyDown}
        >
          <ProviderLogo provider={selected.id} />
          <span className="pselect-value">{selected.label}</span>
          <Icon name="chevronDown" size={15} className="pselect-caret" />
        </button>
        {open && (
          <ul className="combo-list" role="listbox" id={`${id}-list`} aria-labelledby={`${id}-label`}>
            {providers.map((p, i) => (
              <li
                key={p.id}
                id={`${id}-opt-${i}`}
                role="option"
                aria-selected={p.id === value}
                className={classNames("combo-option", i === active && "active")}
                onMouseDown={(e) => e.preventDefault()}
                onMouseEnter={() => setActive(i)}
                onClick={() => choose(i)}
              >
                <ProviderLogo provider={p.id} />
                <span className="combo-option-main">{p.label}</span>
                {p.id === value && <Icon name="check" size={14} className="combo-check" />}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

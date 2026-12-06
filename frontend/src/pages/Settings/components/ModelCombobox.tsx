import { useId, useMemo, useState, type KeyboardEvent } from "react";
import Icon from "../../../components/ui/Icon";
import type { AiModelOption } from "../../../config/aiModelSourceOptions";
import { classNames } from "../../../utils/classNames";

/**
 * Model id with searchable suggestions. Any id can be typed: suggestions only help.
 * ArrowDown opens the list, Enter picks the highlighted suggestion, Escape closes.
 */
export default function ModelCombobox({
  value,
  onChange,
  options,
  error,
  disabled,
  label = "Model",
  placeholder = "e.g. gemini-2.5-pro",
  hint = "Pick a suggestion or enter any model id.",
}: {
  value: string;
  onChange: (value: string) => void;
  options: AiModelOption[];
  error?: string | null;
  disabled?: boolean;
  label?: string;
  placeholder?: string;
  hint?: string;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState<string | null>(null); // null: show every suggestion
  const [active, setActive] = useState(-1);

  const matches = useMemo(() => {
    const q = (query ?? "").trim().toLowerCase();
    if (!q) return options;
    return options.filter((o) => [o.id, o.label, o.hint].some((v) => v.toLowerCase().includes(q)));
  }, [options, query]);

  const pick = (option: AiModelOption) => {
    onChange(option.id);
    setQuery(null);
    setOpen(false);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (!open) setOpen(true);
      setActive((a) => Math.min(matches.length - 1, a + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(0, a - 1));
    } else if (e.key === "Enter" && open && matches[active]) {
      e.preventDefault();
      pick(matches[active]);
    } else if (e.key === "Escape" && open) {
      e.preventDefault();
      setOpen(false);
    }
  };

  const describedBy = `${id}-msg`;
  const showList = open && matches.length > 0;

  return (
    <div className={classNames("field", error && "field-invalid")}>
      <label className="field-label" htmlFor={`${id}-input`}>
        {label}
      </label>
      <div className="combo">
        <input
          id={`${id}-input`}
          className="mono combo-input"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={showList}
          aria-controls={`${id}-list`}
          aria-activedescendant={showList && active >= 0 ? `${id}-opt-${active}` : undefined}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          autoComplete="off"
          spellCheck={false}
          placeholder={placeholder}
          value={value}
          disabled={disabled}
          onChange={(e) => {
            onChange(e.target.value);
            setQuery(e.target.value);
            setOpen(true);
            setActive(-1);
          }}
          onFocus={() => {
            setQuery(null);
            setActive(-1);
          }}
          onClick={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onKeyDown={onKeyDown}
        />
        <button
          type="button"
          className="combo-toggle"
          tabIndex={-1}
          aria-label="Show suggested models"
          disabled={disabled}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            setQuery(null);
            setOpen((o) => !o);
          }}
        >
          <Icon name="chevronDown" size={15} />
        </button>
        {showList && (
          <ul className="combo-list" role="listbox" id={`${id}-list`} aria-label="Suggested models">
            {matches.map((o, i) => (
              <li
                key={o.id}
                id={`${id}-opt-${i}`}
                role="option"
                aria-selected={o.id === value}
                className={classNames("combo-option", i === active && "active")}
                onMouseDown={(e) => e.preventDefault()}
                onMouseEnter={() => setActive(i)}
                onClick={() => pick(o)}
              >
                <span className="combo-option-text">
                  <span className="combo-option-main mono">{o.id}</span>
                  <span className="combo-option-hint">
                    {o.label} · {o.hint}
                  </span>
                </span>
                {o.id === value && <Icon name="check" size={14} className="combo-check" />}
              </li>
            ))}
          </ul>
        )}
      </div>
      <span id={describedBy} className={error ? "field-error" : "field-hint"} role={error ? "alert" : undefined}>
        {error ?? hint}
      </span>
    </div>
  );
}

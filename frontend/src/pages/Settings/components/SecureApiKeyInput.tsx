import { useId, useState } from "react";
import Icon from "../../../components/ui/Icon";
import { classNames } from "../../../utils/classNames";

/**
 * API key entry. A saved key is never sent back by the server (only its "••••abcd" hint), so it is
 * shown as "API key configured"; typing a new key replaces it on save. The visibility toggle only
 * reveals what was typed on this page.
 */
export default function SecureApiKeyInput({
  value,
  onChange,
  savedHint,
  placeholder,
  error,
  disabled,
}: {
  value: string;
  onChange: (value: string) => void;
  /** The server's "••••abcd" hint when a key is stored, else null. */
  savedHint: string | null;
  placeholder: string;
  error?: string | null;
  disabled?: boolean;
}) {
  const id = useId();
  const [visible, setVisible] = useState(false);
  const typed = value.length > 0;

  return (
    <div className={classNames("field", error && "field-invalid")}>
      <div className="field-label-row">
        <label className="field-label" htmlFor={`${id}-input`}>
          API key
        </label>
        {savedHint && (
          <span className="key-saved">
            <Icon name="checkCircle" size={13} />
            API key configured <span className="mono">{savedHint}</span>
          </span>
        )}
      </div>
      <div className="key-input">
        <Icon name="key" size={15} className="key-input-icon" />
        <input
          id={`${id}-input`}
          className="mono"
          type={visible && typed ? "text" : "password"}
          autoComplete="off"
          spellCheck={false}
          data-1p-ignore
          data-lpignore="true"
          placeholder={savedHint ? "Enter a new key to replace the saved one" : placeholder}
          value={value}
          disabled={disabled}
          aria-invalid={error ? true : undefined}
          aria-describedby={`${id}-msg`}
          onChange={(e) => {
            onChange(e.target.value);
            if (!e.target.value) setVisible(false);
          }}
        />
        {typed && (
          <button
            type="button"
            className="input-action"
            onClick={() => setVisible((v) => !v)}
            aria-label={visible ? "Hide API key" : "Show API key"}
            aria-pressed={visible}
          >
            <Icon name={visible ? "eyeOff" : "eye"} size={15} />
          </button>
        )}
      </div>
      <span id={`${id}-msg`} className={error ? "field-error" : "field-hint"} role={error ? "alert" : undefined}>
        {error ??
          (savedHint
            ? "Leave empty to keep the saved key. Keys are stored encrypted and never shown again."
            : "Stored encrypted on the server and never shown again.")}
      </span>
    </div>
  );
}

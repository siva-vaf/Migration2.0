import { useId, useState, type InputHTMLAttributes, type ReactNode } from "react";
import { classNames } from "../../utils/classNames";
import { formatBytes } from "../../utils/formatters";
import Icon from "./Icon";

interface TextFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  hint?: ReactNode;
  error?: string;
}

export function TextField({ label, hint, error, required, className, ...rest }: TextFieldProps) {
  const messageId = useId();
  return (
    <label className={classNames("field", error && "field-invalid", className)}>
      <span className="field-label">
        {label}
        {required && <span className="required">*</span>}
      </span>
      <input
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={error || hint ? messageId : undefined}
        {...rest}
      />
      {error ? (
        <span id={messageId} className="field-error" role="alert">
          {error}
        </span>
      ) : (
        hint && (
          <span id={messageId} className="field-hint">
            {hint}
          </span>
        )
      )}
    </label>
  );
}

/** Password input with a show/hide toggle. */
export function PasswordField({ label, hint, error, required, className, ...rest }: Omit<TextFieldProps, "type">) {
  const [visible, setVisible] = useState(false);
  const messageId = useId();
  return (
    <div className={classNames("field", error && "field-invalid", className)}>
      <label className="field-label" htmlFor={messageId + "-input"}>
        {label}
        {required && <span className="required">*</span>}
      </label>
      <div className="input-with-action">
        <input
          id={messageId + "-input"}
          type={visible ? "text" : "password"}
          required={required}
          aria-invalid={error ? true : undefined}
          aria-describedby={error || hint ? messageId : undefined}
          {...rest}
        />
        <button
          type="button"
          className="input-action"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? "Hide password" : "Show password"}
          aria-pressed={visible}
        >
          <Icon name={visible ? "eyeOff" : "eye"} />
        </button>
      </div>
      {error ? (
        <span id={messageId} className="field-error" role="alert">
          {error}
        </span>
      ) : (
        hint && (
          <span id={messageId} className="field-hint">
            {hint}
          </span>
        )
      )}
    </div>
  );
}

interface FileFieldProps {
  label: string;
  accept: string;
  file: File | null;
  onChange: (file: File | null) => void;
  hint?: string;
  error?: string;
  required?: boolean;
}

export function FileField({ label, accept, file, onChange, hint, error, required }: FileFieldProps) {
  return (
    <label className={classNames("file-drop", file && "file-drop-filled", error && "field-invalid")}>
      <span className="field-label">
        {label}
        {required && <span className="required">*</span>}
      </span>
      <span className="file-drop-body">
        <Icon name={file ? "file" : "upload"} size={20} />
        <span>{file ? `${file.name} · ${formatBytes(file.size)}` : "Click to choose a file"}</span>
      </span>
      {error ? <span className="field-error">{error}</span> : hint && <span className="field-hint">{hint}</span>}
      <input type="file" accept={accept} onChange={(e) => onChange(e.target.files?.[0] ?? null)} />
    </label>
  );
}

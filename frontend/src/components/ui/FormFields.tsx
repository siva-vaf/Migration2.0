import type { InputHTMLAttributes, ReactNode } from "react";
import { classNames } from "../../utils/classNames";
import { formatBytes } from "../../utils/formatters";
import Icon from "./Icon";

interface TextFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  hint?: ReactNode;
  error?: string;
}

export function TextField({ label, hint, error, required, className, ...rest }: TextFieldProps) {
  return (
    <label className={classNames("field", error && "field-invalid", className)}>
      <span className="field-label">
        {label}
        {required && <span className="required">*</span>}
      </span>
      <input required={required} {...rest} />
      {error ? <span className="field-error">{error}</span> : hint && <span className="field-hint">{hint}</span>}
    </label>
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

import type { ReactNode } from "react";
import { classNames } from "../../utils/classNames";

export function LoadingState({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="feedback">
      <span className="spinner" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="feedback feedback-empty">
      <strong>{title}</strong>
      {children}
    </div>
  );
}

export function Alert({
  tone = "error",
  title,
  children,
}: {
  tone?: "error" | "warn" | "info";
  title?: string;
  children: ReactNode;
}) {
  return (
    <div className={classNames("alert", `alert-${tone}`)} role={tone === "error" ? "alert" : undefined}>
      {title && <strong>{title}</strong>}
      <div>{children}</div>
    </div>
  );
}

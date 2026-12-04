import type { ReactNode } from "react";
import { classNames } from "../../utils/classNames";

interface CardProps {
  title?: ReactNode;
  actions?: ReactNode;
  className?: string;
  children: ReactNode;
}

export default function Card({ title, actions, className, children }: CardProps) {
  return (
    <section className={classNames("card", className)}>
      {(title || actions) && (
        <header className="card-head">
          {title && <h2>{title}</h2>}
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

/** A card whose body can be folded away. */
export function CollapsibleCard({
  title,
  defaultOpen = false,
  children,
}: {
  title: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  return (
    <details className="card card-collapsible" open={defaultOpen}>
      <summary>{title}</summary>
      <div className="card-body">{children}</div>
    </details>
  );
}

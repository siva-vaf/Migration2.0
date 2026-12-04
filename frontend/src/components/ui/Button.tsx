import type { AnchorHTMLAttributes, ButtonHTMLAttributes, ReactNode } from "react";
import { classNames } from "../../utils/classNames";
import Icon, { type IconName } from "./Icon";

type Variant = "primary" | "secondary" | "ghost" | "danger";

interface CommonProps {
  variant?: Variant;
  icon?: IconName;
  children?: ReactNode;
}

export default function Button({
  variant = "secondary",
  icon,
  children,
  className,
  ...rest
}: CommonProps & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button className={classNames("btn", `btn-${variant}`, className)} {...rest}>
      {icon && <Icon name={icon} />}
      {children}
    </button>
  );
}

/** A link styled as a button (used for file downloads). */
export function LinkButton({
  variant = "secondary",
  icon,
  children,
  className,
  ...rest
}: CommonProps & AnchorHTMLAttributes<HTMLAnchorElement>) {
  return (
    <a className={classNames("btn", `btn-${variant}`, className)} {...rest}>
      {icon && <Icon name={icon} />}
      {children}
    </a>
  );
}

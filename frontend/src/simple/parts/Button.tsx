import type { ButtonHTMLAttributes } from "react";
import Link from "./Link";

type Kind = "primary" | "secondary" | "quiet" | "danger";

const look = (kind: Kind, small?: boolean) => `sv-btn sv-btn-${kind}${small ? " sv-btn-row" : ""}`;

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  kind?: Kind;
  /** The lower button that stands in a row or a line of text, not in the bar. */
  small?: boolean;
}

/** `kind="primary"` is the one Enter presses, so a screen has at most one. */
export default function Button({ kind = "secondary", small, type = "button", ...rest }: Props) {
  return (
    <button
      type={type}
      className={look(kind, small)}
      data-sv-primary={kind === "primary" && !small ? "" : undefined}
      {...rest}
    />
  );
}

export function ButtonLink({ kind = "secondary", small, href, children, ...rest }: Pick<Props, "kind" | "small" | "children" | "aria-label"> & { href: string }) {
  return (
    <Link href={href} className={look(kind, small)} data-sv-primary={kind === "primary" ? "" : undefined} {...rest}>
      {children}
    </Link>
  );
}

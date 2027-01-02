import { useId, useRef, useState, type Ref } from "react";
import { useCopy } from "../context";
import Link from "./Link";
import { useMenu } from "./useMenu";
import { inWindow } from "../../a11y";

export interface MoreItem {
  label: string;
  /** A press, or somewhere to go. */
  onPick?: () => void;
  href?: string;
  /** Something that is on or off, and whether it is. */
  on?: boolean;
  /** What it does, said where the pointer rests. */
  title?: string;
  /** Said, but not to be pressed now. */
  off?: boolean;
  /** Takes something away: it stands last, under a line. */
  danger?: boolean;
  /** What it is, on a line under its name. */
  says?: string;
}

interface Props {
  items: (MoreItem | false | null | undefined)[];
  button?: Ref<HTMLButtonElement>;
  about?: string;
  /** The page's own thing to do, when there are several ways to do it. */
  label?: string;
  off?: boolean;
}

/** `about` names what it is for where a page has several. What can be done with the whole of what is on the page, and is not done every day. Nothing at all when there is nothing. */
export default function More({ items, button, about, label, off }: Props) {
  const { t } = useCopy();
  const [open, setOpen] = useState(false);
  const id = useId();
  const own = useRef<HTMLButtonElement>(null);
  const { box, onKeyDown } = useMenu(open, setOpen);
  const all = items.filter((x): x is MoreItem => !!x);
  if (!all.length) return null;
  return (
    <span className="sv-menu sv-more sv-noprint" ref={box} onKeyDown={onKeyDown}>
      <button
        ref={button ?? own}
        type="button"
        className={label ? "sv-btn sv-btn-primary sv-more-do" : "sv-textlink sv-small"}
        disabled={off}
        aria-label={about && t("action.more_of", { title: about })}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
      >
        {label ?? t("action.more")}
      </button>
      {open && (
        <span ref={inWindow} className="sv-menu-list" role="menu" id={id} aria-label={label ?? t("action.more")}>
          {all.map((x) =>
            x.href ? (
              <Link key={x.label} role="menuitem" href={x.href}>
                {x.label}
              </Link>
            ) : (
              <button
                key={x.label}
                type="button"
                role={x.on === undefined ? "menuitem" : "menuitemcheckbox"}
                aria-checked={x.on}
                title={x.title}
                disabled={x.off}
                className={x.danger ? "sv-menu-new" : undefined}
                onClick={() => {
                  setOpen(false);
                  x.onPick?.();
                }}
              >
                {x.on !== undefined && (
                  <span className="sv-menu-mark" aria-hidden>
                    {x.on ? "✓" : ""}
                  </span>
                )}
                {x.says ? (
                  <span className="sv-menu-says">
                    {x.label}
                    <span className="sv-small">{x.says}</span>
                  </span>
                ) : (
                  x.label
                )}
              </button>
            ),
          )}
        </span>
      )}
    </span>
  );
}

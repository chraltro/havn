import { useEffect, useRef } from "react";
import { inWindow } from "../../a11y";
import { useCopy } from "../context";
import Cross from "./Cross";
import { useMenu } from "./useMenu";

interface Item {
  label: string;
  run: () => void;
  danger?: boolean;
}

interface Props {
  x: number;
  y: number;
  label: string;
  items: (Item | false | undefined)[];
  close: () => void;
}

/** topInPlace.ts moves the page a pixel and back, which is nobody scrolling. */
const SLACK = 4;

/** What can be done with the tile that was held, where the finger was. */
export default function HoldMenu({ x, y, label, items, close }: Props) {
  const { box, onKeyDown } = useMenu(true, close);
  const shut = useRef(close);
  shut.current = close;
  // The finger that opened it may have taken the keyboard elsewhere, and the tile scrolls away from under it.
  useEffect(() => {
    const key = (e: globalThis.KeyboardEvent) => e.key === "Escape" && shut.current();
    const from = window.scrollY;
    const scroll = () => Math.abs(window.scrollY - from) > SLACK && shut.current();
    document.addEventListener("keydown", key);
    window.addEventListener("scroll", scroll, { passive: true });
    return () => {
      document.removeEventListener("keydown", key);
      window.removeEventListener("scroll", scroll);
    };
  }, []);
  return (
    <span className="sv-menu sv-hold-menu sv-noprint" ref={box} onKeyDown={onKeyDown}>
      <span ref={inWindow} className="sv-menu-list" role="menu" aria-label={label} style={{ left: x, top: y }}>
        {items.map(
          (item) =>
            item && (
              <button key={item.label} type="button" role="menuitem" className={item.danger ? "sv-menu-new" : undefined} onClick={() => (close(), item.run())}>
                {item.label}
              </button>
            ),
        )}
      </span>
    </span>
  );
}

/** The grip and the way to take a tile off, on a page whose tiles are being arranged. */
export function HoldTools({ name, label, still, remove }: { name: string; label: string; still?: boolean; remove: () => void }) {
  const { t } = useCopy();
  return (
    <span className="sv-hold-tools">
      {!still && <span className="sv-grip" title={t("tile.drag")} />}
      <button type="button" className="sv-close" aria-label={`${label}: ${name}`} title={label} onClick={remove}>
        <Cross />
      </button>
    </span>
  );
}

import { useLayoutEffect, useRef, useState } from "react";
import { useCopy } from "../context";
import type { AnswerCard } from "../types";
import AnswerTile from "./AnswerTile";
import HoldMenu, { HoldTools } from "./HoldMenu";
import { inOrder, useLift } from "./lift";

interface Props {
  answers: AnswerCard[];
  pending: boolean;
  checking: string[];
  /** The page is being changed: each card shows its grip and its cross. */
  editing: boolean;
  edit: () => void;
  order: (slug: string, order: string[]) => unknown;
  remove: (answer: AnswerCard) => void;
  /** The ground of each, on a board. */
  tone?: (at: number) => string;
}

/** The answers the reader has put on their front page, which they move and take off as they like. */
export default function FrontCards({ answers, pending, checking, editing, edit, order, remove, tone }: Props) {
  const { t } = useCopy();
  const box = useRef<HTMLUListElement>(null);
  const [menu, setMenu] = useState<{ answer: AnswerCard; x: number; y: number } | null>(null);
  const [columns, setColumns] = useState(1);
  const slugs = answers.map((a) => a.slug);
  useLayoutEffect(() => {
    const count = () => setColumns(getComputedStyle(box.current!).gridTemplateColumns.split(" ").length);
    count();
    window.addEventListener("resize", count);
    return () => window.removeEventListener("resize", count);
  }, []);
  // The last of an odd number is as wide as two.
  const styles = (now: string[]) => Object.fromEntries(now.map((slug, i) => [slug, { "grid-column": columns === 2 && i === now.length - 1 && now.length % 2 ? "1 / -1" : "auto" }]));
  useLift({
    list: box,
    on: true,
    arrangement: inOrder(columns === 1, slugs, styles, order),
    drawn: slugs.join("\n"),
    onHold: (slug, x, y) => setMenu(slug === null ? null : { answer: answers.find((a) => a.slug === slug)!, x, y }),
  });
  return (
    <>
      <ul className={tone ? "sv-cards hb-cards" : "sv-cards"} ref={box} data-holds="" data-arranging={editing ? "" : undefined}>
        {answers.map((a, i) => (
          <AnswerTile
            key={a.slug}
            answer={a}
            tone={tone?.(i)}
            pending={pending}
            checking={checking.includes(a.slug)}
            tools={editing && <HoldTools name={a.title} label={t("dash.off_front")} remove={() => remove(a)} />}
          />
        ))}
      </ul>
      {menu && (
        <HoldMenu
          x={menu.x}
          y={menu.y}
          label={menu.answer.title}
          close={() => setMenu(null)}
          items={[!editing && { label: t("hold.edit"), run: edit }, { label: t("dash.off_front"), run: () => remove(menu.answer), danger: true }]}
        />
      )}
    </>
  );
}

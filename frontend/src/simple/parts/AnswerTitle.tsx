import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { useCopy } from "../context";
import Button from "./Button";
import GrowingName from "./GrowingName";
import Heading from "./Heading";
import More, { type MoreItem } from "./More";

interface Props {
  title: string;
  /** What the tile that led here calls it, when that is something else. */
  shown?: string | null;
  /** Absent for someone who may not rename it. */
  rename?: (title: string) => void;
  /** What else can be done with the answer, after the new name. */
  items?: (MoreItem | false | null | undefined)[];
  /** The button that opens them, for the page to give the keyboard back to. */
  button?: RefObject<HTMLButtonElement | null>;
  /** What stands before them. */
  children?: ReactNode;
}

/** The answer's name, which can be typed over where it stands. Enter or leaving the field keeps it, Escape does not. */
export default function AnswerTitle({ title, shown, rename, items = [], button, children }: Props) {
  const { t } = useCopy();
  const [editing, setEditing] = useState(false);
  const own = useRef<HTMLButtonElement>(null);
  const again = button ?? own;
  const was = useRef(false);
  const drop = useRef(false);
  // The field is gone, and the keyboard with it.
  useEffect(() => {
    if (was.current && !editing && document.activeElement === document.body) again.current?.focus();
    was.current = editing;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editing]);
  return (
    <div className="sv-titlerow">
      <Heading name={shown || title} hidden={editing} />
      {editing ? (
        <>
          <GrowingName className="sv-title-input" label={t("answer.name")} name={title} maxLength={120} autoFocus marked drop={drop} save={(next) => rename?.(next)} done={() => setEditing(false)} />
          <span className="sv-inline">
            {/* Leaving the field saves it, and a press here leaves it. */}
            <Button small onClick={() => setEditing(false)}>
              {t("action.save")}
            </Button>
            <Button small kind="quiet" onPointerDown={() => (drop.current = true)} onClick={() => setEditing(false)}>
              {t("action.cancel")}
            </Button>
          </span>
        </>
      ) : (
        <>
          {children}
          <More button={again} items={[rename && { label: t("answer.rename"), onPick: () => setEditing(true) }, ...items]} />
        </>
      )}
      {shown && shown !== title && !editing && <p className="sv-small sv-title-own">{t("answer.named", { title })}</p>}
    </div>
  );
}

import { useCopy } from "../context";
import type { ReplyTo } from "../types";
import Button from "./Button";

interface Props {
  to: ReplyTo;
  /** Send the same words as a wish for another calculation. */
  change?: () => void;
  /** Ask them as a question of their own. */
  ask?: () => void;
  disabled?: boolean;
}

/** What is said to somebody who doubted them or asked on, over the answer it is about. */
export default function Reply({ to, change, ask, disabled }: Props) {
  const { t } = useCopy();
  return (
    <section className="sv-panel sv-reply" role="status">
      <p className="sv-small sv-typed-in">{t("reply.asked", { text: to.asked })}</p>
      {to.first && <p>{to.first}</p>}
      {to.lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
      {to.not_here && ask ? (
        <Button small disabled={disabled} onClick={ask}>
          {t("reply.ask")}
        </Button>
      ) : (
        change && (
          <p className="sv-small">
            <button type="button" className="sv-textlink sv-noprint" disabled={disabled} onClick={change}>
              {t("reply.change")}
            </button>
          </p>
        )
      )}
    </section>
  );
}

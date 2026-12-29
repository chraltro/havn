import { useCopy } from "../context";
import type { ReplyTo } from "../types";
import Opening from "./Opening";
import Prices from "./Prices";

interface Props {
  to: ReplyTo;
  /** Send the same words as a wish for another calculation. */
  change?: () => void;
  disabled?: boolean;
}

/** What the numbers on the page say to somebody who doubted them or asked on, over the answer it is about. */
export default function Reply({ to, change, disabled }: Props) {
  const { t } = useCopy();
  return (
    <section className="sv-panel sv-reply" role="status">
      <p className="sv-small sv-typed-in">{t("reply.asked", { text: to.asked })}</p>
      {to.rows?.length && !to.prices ? (
        <Opening of={{ rows: to.rows, first: to.first, about: null, rest: null, where: null, said: null, why: [] }} label={to.asked} page />
      ) : (
        to.first && <p className={to.prices ? undefined : "sv-opening-first"}>{to.first}</p>
      )}
      {to.prices && <Prices rows={to.rows ?? []} />}
      {to.lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
      {change && (
        <p className="sv-small">
          <button type="button" className="sv-textlink sv-noprint" disabled={disabled} onClick={change}>
            {t("reply.change")}
          </button>
        </p>
      )}
    </section>
  );
}

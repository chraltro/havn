import { Fragment, useId, useState, type ReactNode } from "react";
import { useCopy } from "../context";
import type { Opening as Found, OpeningRow } from "../types";
import Disclosure from "./Disclosure";
import { PriceOf } from "./Prices";

type OnOpen = (row: OpeningRow) => (() => void) | undefined;

/** A size keeps to its name, so that "Drill 18 V" is never read as "Drill 18", and "AS" does not stand on a line alone. */
const together = (name: string) => name.replace(/ (?=\d|\S{1,3}$)/g, "\u00a0").replace(/(\d) (?=\S{1,3}(?: |$))/g, "$1\u00a0");

/** How it comes to be so for one of them, and what it must cost. */
function Detail({ of, rows }: { of: NonNullable<OpeningRow["detail"]>; rows?: () => void }) {
  const { t } = useCopy();
  return (
    <div className="sv-opening-detail">
      {of.lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
      {of.price && (
        <>
          <PriceOf of={of.price} />
          <p className="sv-small">{of.price.note}</p>
        </>
      )}
      {rows && (
        <button type="button" className="sv-textlink sv-small sv-noprint" onClick={rows}>
          {t("opening.rows")}
        </button>
      )}
    </div>
  );
}

/**
 * The names and their numbers, the way the server put them: the same on every page that shows the answer. With `more`
 * a press on one opens what there is to say of it, right under it.
 */
export function Names({ of, label, onOpen, more }: { of: Found; label: string; onOpen?: OnOpen; more?: boolean }) {
  const { t } = useCopy();
  const id = useId();
  const [shown, setShown] = useState<string | null>(null);
  const { rows } = of;
  if (!rows.length) return null;
  return (
    <>
      {of.about && <p className="sv-opening-about">{of.about}</p>}
      <table className="sv-opening-names" aria-label={label} data-one={rows.length === 1 ? "" : undefined}>
        <tbody>
          {rows.map((r, i) => {
            const behind = onOpen?.(r);
            const detail = more ? r.detail : null;
            const on = shown === r.label;
            const open = detail ? () => setShown(on ? null : r.label) : behind;
            return (
              <Fragment key={i}>
                <tr data-opens={open ? "" : undefined} onClick={open}>
                  <th scope="row">{together(r.label)}</th>
                  <td className={r.value < 0 ? "sv-minus" : undefined}>
                    {detail ? (
                      <button type="button" className="sv-cell sv-cell-more" aria-expanded={on} aria-controls={`${id}${i}`} aria-label={t("opening.more", { value: `${r.label} ${r.text}` })}>
                        {r.text}
                      </button>
                    ) : open ? (
                      <button type="button" className="sv-cell" aria-label={t("table.open", { value: `${r.label} ${r.text}` })}>
                        {r.text}
                      </button>
                    ) : (
                      r.text
                    )}
                  </td>
                </tr>
                {detail && on && (
                  <tr id={`${id}${i}`} className="sv-opening-more">
                    <td colSpan={2}>
                      <Detail of={detail} rows={behind} />
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </>
  );
}

/**
 * What an answer to who or which opens with: yes or no when that was asked, the names, what the rest of them do, and
 * what to make of it. On its own page `children` stand with the reasons, under one line that opens. `bare` is for a
 * place that shows the names itself. `onOpen` gives what a press on one of them does.
 */
export default function Opening({ of, label, page, bare, onOpen, children }: { of: Found; label: string; page?: boolean; bare?: boolean; onOpen?: OnOpen; children?: ReactNode }) {
  const { t } = useCopy();
  const after = [of.rest, of.where].filter(Boolean).join(" ");
  return (
    <div className="sv-opening">
      {page && of.first && of.asked && <p className="sv-opening-asked">«{of.asked}»</p>}
      {of.first && <p className="sv-opening-first">{of.first}</p>}
      {!bare && <Names of={of} label={label} onOpen={onOpen} more={page} />}
      {page && of.rows.some((r) => r.detail?.price) && <p className="sv-small sv-hint sv-noprint">{t(of.rows.length > 1 ? "opening.press" : "opening.press_one")}</p>}
      {after && <p className="sv-opening-rest">{after}</p>}
      {of.said && <p className="sv-opening-said">{of.said}</p>}
      {page && (of.why.length > 0 || children) && (
        <Disclosure label={t("opening.why")} print>
          {of.why.map((line) => (
            <p key={line} className="sv-opening-why">
              {line}
            </p>
          ))}
          {children}
        </Disclosure>
      )}
    </div>
  );
}

import { useCopy } from "../context";
import type { Opening as Found, OpeningRow } from "../types";

type OnOpen = (row: OpeningRow) => (() => void) | undefined;

/** A size keeps to its name, so that "Drill 18 V" is never read as "Drill 18", and "AS" does not stand on a line alone. */
const together = (name: string) => name.replace(/ (?=\d|\S{1,3}$)/g, "\u00a0").replace(/(\d) (?=\S{1,3}(?: |$))/g, "$1\u00a0");

/** The names and their numbers, the way the server put them: the same on every page that shows the answer. */
export function Names({ of, label, onOpen }: { of: Found; label: string; onOpen?: OnOpen }) {
  const { t } = useCopy();
  const { rows } = of;
  if (!rows.length) return null;
  return (
    <>
      {of.about && <p className="sv-opening-about">{of.about}</p>}
      <div className="sv-opening-list" data-long={rows.some((r) => r.label.split(/[\s-]+/).some((word) => word.length > 13)) ? "" : undefined}>
        <table className="sv-opening-names" aria-label={label} data-one={rows.length === 1 ? "" : undefined}>
          <tbody>
            {rows.map((r, i) => {
              const open = onOpen?.(r);
              return (
                <tr key={i} data-opens={open ? "" : undefined} onClick={open}>
                  <th scope="row">{together(r.label)}</th>
                  <td className={r.value < 0 ? "sv-minus" : undefined}>
                    {open ? (
                      <button type="button" className="sv-cell" aria-label={t("table.open", { value: `${r.label} ${r.text}` })}>
                        {r.text}
                      </button>
                    ) : (
                      <span className="sv-amount">{r.text}</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}

/**
 * What an answer to who or which opens with: the names, and what the rest of them have. `bare` is for a place that
 * shows the names itself, and `time` the period it writes over them. `onOpen` gives what a press on one of them does.
 */
export default function Opening({ of, label, bare, time, onOpen }: { of: Found; label: string; bare?: boolean; time?: string | null; onOpen?: OnOpen }) {
  // What the rest have is counted from the names above it. A chart shows other names, and says itself what it leaves out.
  const where = bare && time && of.where?.replace(/\.$/, "").toLowerCase() === time.toLowerCase() ? null : of.where;
  const after = [bare ? of.total : of.rest, where].filter(Boolean).join(" ");
  return (
    <div className="sv-opening">
      {!bare && <Names of={of} label={label} onOpen={onOpen} />}
      {after && <p className="sv-opening-rest">{after}</p>}
    </div>
  );
}

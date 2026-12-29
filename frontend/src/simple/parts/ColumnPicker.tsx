import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useCopy } from "../context";
import { whole } from "../format";
import { animate, reducedMotion, TRAVEL_MS } from "../motion";
import type { Decisions, ReviewTable, SeenByPeople } from "../types";
import Button from "./Button";

const tableKey = (t: ReviewTable) => `${t.schema}.${t.name}`;

export function decisionsOf(tables: ReviewTable[]): Decisions {
  return Object.fromEntries(tables.map((t) => [tableKey(t), Object.fromEntries(t.columns.map((c) => [c.name, c.visible]))]));
}

export function peopleOf(tables: ReviewTable[]): SeenByPeople {
  return Object.fromEntries(tables.map((t) => [tableKey(t), t.columns.filter((c) => c.people).map((c) => c.name).sort()]));
}

export function countHidden(d: Decisions) {
  const all = Object.values(d).flatMap((t) => Object.values(t));
  return { hidden: all.filter((v) => !v).length, total: all.length };
}

const VISIBLE_ID = "sv-visible";

/** How many are hidden, for the bar, with the way down to the ones that are not. */
export function ColumnCount({ decisions }: { decisions: Decisions }) {
  const { t } = useCopy();
  const { hidden, total } = countHidden(decisions);
  const jump = () => {
    const h = document.getElementById(VISIBLE_ID);
    h?.focus({ preventScroll: true });
    h?.scrollIntoView?.({ block: "start", behavior: reducedMotion() ? "auto" : "smooth" });
  };
  return (
    <>
      <span aria-live="polite">{t("columns.count", { hidden, total })}</span>
      {total > hidden && (
        <button type="button" className="sv-textlink" onClick={jump}>
          {t("columns.see_visible", { count: total - hidden })}
        </button>
      )}
    </>
  );
}

interface Props {
  tables: ReviewTable[];
  decisions: Decisions;
  onChange: (d: Decisions) => void;
  people: SeenByPeople;
  onPeople: (p: SeenByPeople) => void;
  disabled?: boolean;
}

interface Move {
  key: string;
  from: DOMRect;
  table: string;
  listTop: number;
  hiding: boolean;
  focus: string | null;
}

/** Hidden columns first, each with its reason; the visible ones below, by table. */
export default function ColumnPicker({ tables, decisions, onChange, people, onPeople, disabled }: Props) {
  const { locale, t } = useCopy();
  const root = useRef<HTMLDivElement>(null);
  const move = useRef<Move | null>(null);
  const find = (key: string) => root.current?.querySelector<HTMLElement>(`[data-col=${JSON.stringify(key)}]`);
  const listOf = (table: string) => root.current?.querySelector<HTMLElement>(`[data-list=${JSON.stringify(table)}]`);

  const letPeople = (table: string, column: string, see: boolean) => {
    const others = (people[table] ?? []).filter((c) => c !== column);
    onPeople({ ...people, [table]: see ? [...others, column].sort() : others });
  };

  // A column that is believed to be private asks once more. The way out stands where the button was, so a press too many opens nothing.
  const [asking, setAsking] = useState<string | null>(null);
  const wasAsking = useRef<string | null>(null);
  useEffect(() => {
    if (asking) root.current?.querySelector<HTMLElement>("[data-ask-no]")?.focus({ preventScroll: true });
    else if (wasAsking.current) find(wasAsking.current)?.focus({ preventScroll: true });
    wasAsking.current = asking;
  }, [asking]);

  const set = (table: string, column: string, visible: boolean) => {
    const key = `${table}.${column}`;
    const button = find(key);
    if (button) {
      const list = button.closest("ul, ol");
      const mates = [...(list?.querySelectorAll<HTMLElement>("[data-col]") ?? [])];
      const i = mates.indexOf(button);
      move.current = {
        key,
        from: button.getBoundingClientRect(),
        table,
        listTop: listOf(table)?.getBoundingClientRect().top ?? 0,
        hiding: !visible,
        focus: (mates[i + 1] ?? mates[i - 1])?.dataset.col ?? null,
      };
    }
    wasAsking.current = null;
    setAsking(null);
    onChange({ ...decisions, [table]: { ...decisions[table], [column]: visible } });
  };

  useLayoutEffect(() => {
    const m = move.current;
    move.current = null;
    if (!m) return;
    // Hiding a column adds a row above the list being worked in. Scrolling by
    // the same amount keeps that list still under the pointer.
    if (m.hiding) {
      const top = listOf(m.table)?.getBoundingClientRect().top;
      if (top !== undefined && top !== m.listTop) window.scrollBy(0, top - m.listTop);
    }
    const el = find(m.key);
    const next = (m.focus && find(m.focus)) || el;
    next?.focus({ preventScroll: true });
    if (!el || reducedMotion()) return;
    const to = el.getBoundingClientRect();
    el.classList.add("sv-moving");
    const run = animate(
      el,
      [{ transform: `translate(${m.from.left - to.left}px, ${m.from.top - to.top}px)` }, { transform: "none" }],
      TRAVEL_MS,
    );
    const settle = () => el.classList.remove("sv-moving");
    if (run) run.onfinish = settle;
    else settle();
  }, [decisions]);

  const who = (table: string, column: string, name: string) => {
    const see = people[table]?.includes(column) ?? false;
    return (
      <>
        {" "}
        {t(see ? "columns.people" : "columns.nobody")}{" "}
        <button
          type="button"
          className="sv-textlink"
          disabled={disabled}
          aria-label={`${t(see ? "columns.from_people" : "columns.let_people")}: ${name}`}
          onClick={() => letPeople(table, column, !see)}
        >
          {t(see ? "columns.from_people" : "columns.let_people")}
        </button>
      </>
    );
  };

  const rows = tables.flatMap((table) =>
    table.columns.filter((c) => !decisions[tableKey(table)]?.[c.name]).map((column) => ({ table, column })),
  );

  return (
    <div ref={root} className="sv-picker">
      <section className="sv-section">
        <h2>{t("columns.hidden")}</h2>
        <p>{t(rows.length ? "columns.hidden_text" : "columns.none_hidden")}</p>
        <ul className="sv-rows sv-hidden">
          {rows.map(({ table, column }) => (
            <li key={`${tableKey(table)}.${column.name}`}>
              <span className="sv-col">{column.label ?? column.name}</span>
              <span className="sv-small">
                <span>
                  {column.reason
                    ? t("columns.because", { table: table.label, reason: column.reason })
                    : t("columns.by_you", { table: table.label })}
                </span>
                {!column.fixed && who(tableKey(table), column.name, column.label ?? column.name)}
              </span>
              {!column.fixed && asking === `${tableKey(table)}.${column.name}` && (
                <span className="sv-ask-again" role="group" aria-label={t("columns.ask", { column: column.label ?? column.name })}>
                  <span>{t("columns.ask", { column: column.label ?? column.name })}</span>
                  <Button small disabled={disabled} onClick={() => set(tableKey(table), column.name, true)}>
                    {t("columns.ask_yes")}
                  </Button>
                  <Button small data-ask-no disabled={disabled} onClick={() => setAsking(null)}>
                    {t("action.cancel")}
                  </Button>
                </span>
              )}
              {!column.fixed && asking !== `${tableKey(table)}.${column.name}` && (
                <Button
                  small
                  disabled={disabled}
                  data-col={`${tableKey(table)}.${column.name}`}
                  aria-label={t("columns.show_named", { column: column.label ?? column.name, table: table.label })}
                  onClick={() =>
                    column.reason ? setAsking(`${tableKey(table)}.${column.name}`) : set(tableKey(table), column.name, true)
                  }
                >
                  {t("columns.show")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      </section>
      <section className="sv-section">
        <h2 id={VISIBLE_ID} tabIndex={-1}>
          {t("columns.visible")}
        </h2>
        <p>{t("columns.visible_text")}</p>
        {tables.map((table) => {
          const key = tableKey(table);
          return (
            <div key={key} data-list={key}>
              <h3 className="sv-table-name">
                {table.label} <span>{t("columns.table_rows", { rows: whole(locale, table.row_count) })}</span>
              </h3>
              <ul className="sv-visible">
                {table.columns
                  .filter((c) => decisions[key]?.[c.name])
                  .map((c) => (
                    <li key={c.name}>
                      <button
                        type="button"
                        className="sv-btn sv-btn-secondary sv-btn-row"
                        disabled={disabled}
                        data-col={`${key}.${c.name}`}
                        aria-label={t("columns.hide_named", { column: c.label ?? c.name, table: table.label })}
                        onClick={() => set(key, c.name, false)}
                      >
                        {c.label ?? c.name}
                        <span className="sv-toggle-word">{t("columns.hide")}</span>
                      </button>
                    </li>
                  ))}
              </ul>
            </div>
          );
        })}
      </section>
    </div>
  );
}

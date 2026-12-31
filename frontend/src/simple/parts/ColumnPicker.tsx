import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { brought } from "../brought";
import { useCopy } from "../context";
import { whole } from "../format";
import { animate, reducedMotion, TRAVEL_MS } from "../motion";
import type { Decisions, LeftOut, ReviewColumn, ReviewTable, SeenByPeople } from "../types";
import Button from "./Button";

const tableKey = (t: ReviewTable) => `${t.schema}.${t.name}`;

export function decisionsOf(tables: ReviewTable[]): Decisions {
  return Object.fromEntries(tables.map((t) => [tableKey(t), Object.fromEntries(t.columns.map((c) => [c.name, c.visible]))]));
}

export function peopleOf(tables: ReviewTable[]): SeenByPeople {
  return Object.fromEntries(tables.map((t) => [tableKey(t), t.columns.filter((c) => c.people).map((c) => c.name).sort()]));
}

export function outOf(tables: ReviewTable[]): LeftOut {
  return Object.fromEntries(tables.map((t) => [tableKey(t), t.columns.filter((c) => c.out).map((c) => c.name)]));
}

export function countHidden(d: Decisions, out: LeftOut = {}) {
  const all = Object.entries(d).flatMap(([t, cols]) => Object.keys(cols).filter((c) => !out[t]?.includes(c)).map((c) => cols[c]));
  return { hidden: all.filter((v) => !v).length, total: all.length };
}

/** From this many columns on, the tables are folded. */
const LONG = 60;

const VISIBLE_ID = "sv-visible";

/** How many are hidden, for the bar, with the way down to the ones that are not. */
export function ColumnCount({ decisions, out }: { decisions: Decisions; out?: LeftOut }) {
  const { t } = useCopy();
  const { hidden, total } = countHidden(decisions, out);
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
  /** With this, a column can be left out of the load altogether. */
  out?: LeftOut;
  onOut?: (o: LeftOut) => void;
  disabled?: boolean;
}

interface Row {
  table: ReviewTable;
  column: ReviewColumn;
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
export default function ColumnPicker({ tables, decisions, onChange, people, onPeople, out = {}, onOut, disabled }: Props) {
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

  const isOut = (table: ReviewTable, column: string) => !!out[tableKey(table)]?.includes(column);
  const leave = (table: string, column: string, away: boolean) => {
    const others = (out[table] ?? []).filter((c) => c !== column);
    onOut?.({ ...out, [table]: away ? [...others, column] : others });
  };
  const away = tables.flatMap((table) => table.columns.filter((c) => isOut(table, c.name)).map((column) => ({ table, column })));
  const rows = tables.flatMap((table) =>
    table.columns.filter((c) => !decisions[tableKey(table)]?.[c.name] && !isOut(table, c.name)).map((column) => ({ table, column })),
  );

  const hiddenRow = ({ table, column }: Row) => (
    <li key={`${tableKey(table)}.${column.name}`}>
      <span className="sv-col">{column.label ?? column.name}</span>
      <span className="sv-small">
        <span>
          {column.reason
            ? t("columns.because", { table: table.label, reason: column.reason })
            : t("columns.by_you", { table: table.label })}
        </span>
        {!column.fixed && who(tableKey(table), column.name, column.label ?? column.name)}
        {onOut && column.optional && (
          <>
            {" "}
            <button
              type="button"
              className="sv-textlink"
              disabled={disabled}
              aria-label={`${t("columns.leave_out")}: ${column.label ?? column.name}`}
              onClick={() => leave(tableKey(table), column.name, true)}
            >
              {t("columns.leave_out")}
            </button>
          </>
        )}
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
  );
  const shownRow = (key: string, table: ReviewTable, c: ReviewColumn) => (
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
  );
  const leaveAll = (some: Row[]) => {
    const next = { ...out };
    for (const { table, column } of some) next[tableKey(table)] = [...(next[tableKey(table)] ?? []), column.name];
    onOut?.(next);
  };
  /** Columns nobody has filled in stand folded, with one press to leave them all out. */
  const folded = (some: Row[], list: ReactNode) => {
    const can = some.filter((r) => r.column.optional);
    if (!some.length) return null;
    return (
      <details className="sv-group">
        <summary>{t("columns.empty", { count: some.length })}</summary>
        {onOut && !!can.length && (
          <Button small kind="quiet" disabled={disabled} onClick={() => leaveAll(can)}>
            {t("columns.empty_out")}
          </Button>
        )}
        {list}
      </details>
    );
  };

  const hiddenList = (some: Row[]) => (
    <>
      <ul className="sv-rows sv-hidden">{some.filter((r) => !r.column.empty).map(hiddenRow)}</ul>
      {folded(some.filter((r) => r.column.empty), <ul className="sv-rows sv-hidden">{some.filter((r) => r.column.empty).map(hiddenRow)}</ul>)}
    </>
  );
  // With whole registers to look through, each table is a line to open.
  const long = tables.reduce((n, table) => n + table.columns.length, 0) > LONG;

  return (
    <div ref={root} className="sv-picker">
      <section className="sv-section">
        <h2>{t("columns.hidden")}</h2>
        <p>{t(!rows.length ? "columns.none_hidden" : brought().ShowSomebody ? "columns.hidden_text" : "columns.hidden_alone")}</p>
        {long
          ? tables.map((table) => {
              const own = rows.filter((r) => r.table === table);
              return (
                !!own.length && (
                  <details key={tableKey(table)} className="sv-group">
                    <summary>
                      {table.label}
                      <span className="sv-small">{t("columns.group_hidden", { count: own.length })}</span>
                    </summary>
                    {hiddenList(own)}
                  </details>
                )
              );
            })
          : hiddenList(rows)}
      </section>
      {!!away.length && (
        <section className="sv-section">
          <h2>{t("columns.out")}</h2>
          <p>{t("columns.out_text")}</p>
          <ul className="sv-visible">
            {away.map(({ table, column }) => (
              <li key={`${tableKey(table)}.${column.name}`}>
                <button
                  type="button"
                  className="sv-btn sv-btn-secondary sv-btn-row"
                  disabled={disabled}
                  aria-label={t("columns.fetch_named", { column: column.label ?? column.name, table: table.label })}
                  onClick={() => leave(tableKey(table), column.name, false)}
                >
                  {column.label ?? column.name}
                  <span className="sv-toggle-word">{t("columns.fetch")}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="sv-section">
        <h2 id={VISIBLE_ID} tabIndex={-1}>
          {t("columns.visible")}
        </h2>
        <p>{t("columns.visible_text")}</p>
        {tables.map((table) => {
          const key = tableKey(table);
          const shown = table.columns.filter((c) => decisions[key]?.[c.name] && !isOut(table, c.name));
          const empty = shown.filter((c) => c.empty);
          const list = (
            <>
              <ul className="sv-visible">{shown.filter((c) => !c.empty).map((c) => shownRow(key, table, c))}</ul>
              {folded(
                empty.map((column) => ({ table, column })),
                <ul className="sv-visible">{empty.map((c) => shownRow(key, table, c))}</ul>,
              )}
            </>
          );
          const rowsIn = t("columns.table_rows", { rows: whole(locale, table.row_count) });
          if (long)
            return (
              <details key={key} data-list={key} className="sv-group">
                <summary>
                  {table.label}
                  <span className="sv-small">{t("columns.group_visible", { count: shown.length, rows: rowsIn })}</span>
                </summary>
                {list}
              </details>
            );
          return (
            <div key={key} data-list={key}>
              <h3 className="sv-table-name">
                {table.label} <span>{rowsIn}</span>
              </h3>
              {list}
            </div>
          );
        })}
      </section>
    </div>
  );
}

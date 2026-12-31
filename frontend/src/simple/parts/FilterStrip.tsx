import { useEffect, useId, useRef, useState } from "react";
import { useCopy } from "../context";
import { allOf, chosenNow, dashboards, isPicked, NOTHING_PICKED, type Dashboard, type Filter, type Picked, type SavedView } from "../dashboards";
import { readable } from "../../charts/columns";
import { periodText } from "../../charts/format";
import Slicer from "../../filters/Slicer";
import { optionText, pressedText, shownAs } from "../../filters/words";
import { useDismiss, inWindow } from "../../a11y";

/** The filters of a dashboard, what is pressed in its charts, and the choices somebody has saved. Nothing where it has none of them. */
export default function FilterStrip({ board, picked, onPick, onView }: {
  board: Dashboard;
  picked: Picked;
  onPick: (picked: Picked) => void;
  /** A saved view, or null for everything again. */
  onView: (view: SavedView | null) => void;
}) {
  const { locale, t } = useCopy();
  const { parameters = [], saved_views: views = [], starts = {} } = board;
  // The others stand on the page.
  const filters = (board.filters ?? []).filter((f) => !board.tiles.some((x) => x.filter?.id === f.id));
  const now = chosenNow(board, picked);
  const begins = Object.keys(starts).length > 0;
  const moved = isPicked(picked) && (picked.clicks.length > 0 || Object.keys(picked.parameters).length > 0 || sorted(now) !== sorted(chosenNow(board, NOTHING_PICKED)));
  const any = picked.clicks.length > 0 || Object.keys(picked.parameters).length > 0 || Object.keys(now).length > 0;
  if (!filters.length && !parameters.length && !views.length && !any && !moved) return null;
  const set = (column: string, value: unknown) => onPick(withFilter(board, picked, column, value));
  const view = views.find((v) => same({ ...v, filters: chosenNow({}, v) }, { ...picked, filters: now }));
  return (
    <section className="sv-filters sv-noprint" aria-label={t("filter.strip")}>
      {filters.map((f) => {
        const hidden = starts[f.column] === null && !(f.column in picked.filters);
        return ["buttons", "slider"].includes(shownAs(f)) ? (
          <div key={f.id} className={`sv-filter-${shownAs(f)}`}>
            <Slicer filter={f} value={now[f.column] ?? null} unseen={hidden} set={(value) => set(f.column, value)} load={() => dashboards.options(board.id, f.id)} locale={locale} />
          </div>
        ) : (
          <Choice key={f.id} id={board.id} filter={f} value={now[f.column] ?? null} hidden={hidden} set={(value) => set(f.column, value)} />
        );
      })}
      {parameters.map((p) => (
        <Typed
          key={p.name}
          label={p.label || p.name}
          type={p.type === "date" || p.type === "number" ? p.type : "text"}
          value={String(picked.parameters[p.name] ?? p.default ?? "")}
          set={(value) => onPick({ ...picked, parameters: { ...picked.parameters, [p.name]: value } })}
        />
      ))}
      {views.length > 0 && (
        <label className="sv-filter">
          <span>{t("filter.views")}</span>
          <select className="sv-btn sv-btn-row" value={view?.id ?? ""} onChange={(e) => onView(views.find((v) => v.id === e.target.value) ?? null)}>
            <option value="">{t("filter.view_none")}</option>
            {views.map((v) => (
              <option key={v.id} value={v.id}>
                {v.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {picked.clicks.map((c) => {
        const name = board.filters?.find((f) => f.column === c.column)?.label || readable(c.column);
        return (
          <button key={c.widget} type="button" className="sv-pressed" aria-label={t("filter.let_go", { name })} onClick={() => onPick({ ...picked, clicks: picked.clicks.filter((x) => x !== c) })}>
            {name}: {/^\d{4}-\d\d-\d\d/.test(String(c.value)) ? periodText(locale, String(c.value).slice(0, 10), "month") : pressedText(locale, c.value)} <span aria-hidden>×</span>
          </button>
        );
      })}
      {any && (
        <button type="button" className="sv-textlink" onClick={() => onPick(allOf(board))}>
          {t("filter.clear")}
        </button>
      )}
      {begins && moved && (
        <button type="button" className="sv-textlink" onClick={() => onPick(NOTHING_PICKED)}>
          {t("filter.start")}
        </button>
      )}
    </section>
  );
}

const sorted = (o: Record<string, unknown>) => JSON.stringify(Object.entries(o).sort(([a], [b]) => a.localeCompare(b)));
const same = (a: Picked, b: Picked) => sorted(a.filters) === sorted(b.filters) && JSON.stringify(a.clicks) === JSON.stringify(b.clicks) && isPicked(b);

/** `picked` with one filter set to something else, or emptied. One the dashboard starts with is then empty, and not as it starts. */
export function withFilter(board: Pick<Dashboard, "starts">, picked: Picked, column: string, value: unknown): Picked {
  const { [column]: _was, ...rest } = picked.filters;
  const none = value === null || value === "" || (Array.isArray(value) && !value.length);
  return { ...picked, filters: none ? (column in (board.starts ?? {}) ? { ...rest, [column]: "" } : rest) : { ...rest, [column]: value } };
}

/** A field that is sent when it is left or Enter is pressed, not for every letter. */
function Typed({ label, type, value, set, placeholder }: { label: string; type: "date" | "number" | "text"; value: string; set: (value: string) => void; placeholder?: string }) {
  const [typed, setTyped] = useState(value);
  useEffect(() => setTyped(value), [value]);
  const send = () => typed !== value && set(typed.trim());
  return (
    <label className="sv-filter">
      <span>{label}</span>
      <input type={type} value={typed} placeholder={placeholder} onChange={(e) => setTyped(e.target.value)} onBlur={send} onKeyDown={(e) => e.key === "Enter" && send()} />
    </label>
  );
}

function Choice({ id, filter, value, set, hidden }: { id: string; filter: Filter; value: unknown; hidden?: boolean; set: (value: unknown) => void }) {
  const { locale, t } = useCopy();
  const name = filter.label || readable(filter.column);
  const listed = filter.type === "dropdown" || filter.type === "multi_select";
  const [options, setOptions] = useState<string[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!listed) return;
    let here = true;
    dashboards.options(id, filter.id).then((o) => here && setOptions(o.options), () => here && setFailed(true));
    return () => {
      here = false;
    };
  }, [id, filter.id, listed]);
  if (filter.type === "date_range" || filter.type === "number_range") {
    const [low, high, type] = filter.type === "date_range" ? (["from", "to", "date"] as const) : (["min", "max", "number"] as const);
    const now = (value ?? {}) as Record<string, unknown>;
    const put = (side: string) => (typed: string) => {
      const next = { [low]: now[low] ?? null, [high]: now[high] ?? null, [side]: typed === "" ? null : type === "number" ? Number(typed) : typed };
      set(next[low] === null && next[high] === null ? null : next);
    };
    return (
      <>
        <Typed label={t(`filter.${low}`, { name })} type={type} value={String(now[low] ?? "")} set={put(low)} />
        <Typed label={t(`filter.${high}`, { name })} type={type} value={String(now[high] ?? "")} set={put(high)} />
      </>
    );
  }
  if (filter.type === "text") return <Typed label={name} type="text" value={String(value ?? "")} placeholder={filter.placeholder} set={set} />;
  if (filter.type === "toggle")
    return (
      <label className="sv-filter">
        <span>{name}</span>
        <select className="sv-btn sv-btn-row" value={value ? "1" : ""} onChange={(e) => set(e.target.value ? true : null)}>
          <option value="">{t("filter.all")}</option>
          <option value="1">{t("filter.yes")}</option>
        </select>
      </label>
    );
  if (filter.type === "multi_select") return <Several name={name} options={options ?? []} failed={failed} chosen={Array.isArray(value) ? value.map(String) : []} set={(all) => set(all.length ? all : null)} />;
  const now = value === null ? "" : String(value);
  return (
    <label className="sv-filter">
      <span>{name}</span>
      <select className="sv-btn sv-btn-row" value={now} onChange={(e) => set(e.target.value || null)}>
        <option value="">{t(hidden ? "filter.hidden" : failed ? "filter.failed" : "filter.all")}</option>
        {now && !options?.includes(now) && <option value={now}>{optionText(locale, now)}</option>}
        {options?.filter(Boolean).map((o) => (
          <option key={o} value={o}>
            {optionText(locale, o)}
          </option>
        ))}
      </select>
    </label>
  );
}

function Several({ name, options, chosen, failed, set }: { name: string; options: string[]; chosen: string[]; failed: boolean; set: (all: string[]) => void }) {
  const { locale, t } = useCopy();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const list = useId();
  useDismiss(open, () => setOpen(false), [box]);
  return (
    <div className="sv-filter" ref={box}>
      <span id={`${list}-of`}>{name}</span>
      <div className="sv-menu">
        <button type="button" className="sv-btn sv-btn-row" aria-expanded={open} aria-controls={list} aria-describedby={`${list}-of`} onClick={() => setOpen(!open)}>
          {chosen.length === 0 ? t("filter.all") : chosen.length === 1 ? optionText(locale, chosen[0]) : t("filter.some", { count: chosen.length })}
        </button>
        {open && (
          <div ref={inWindow} id={list} className="sv-filter-list" role="group" aria-labelledby={`${list}-of`}>
            {failed && <p className="sv-small">{t("filter.failed")}</p>}
            {options.filter(Boolean).map((o) => (
              <label key={o} className="sv-check">
                <input type="checkbox" checked={chosen.includes(o)} onChange={(e) => set(e.target.checked ? [...chosen, o] : chosen.filter((x) => x !== o))} />
                <span>{optionText(locale, o)}</span>
              </label>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

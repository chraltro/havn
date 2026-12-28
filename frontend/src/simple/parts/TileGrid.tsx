import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type PointerEvent, type ReactNode } from "react";
import { useCopy } from "../context";
import type { Form, Grain, Order, Size, Tile as TileData } from "../dashboards";
import type { StringId } from "../strings";
import { UNSIZED, coloured } from "../tileLook";
import { animate, reducedMotion, TRAVEL_MS } from "../motion";
import { surface } from "../../charts/style";
import Button, { ButtonLink } from "./Button";
import Tile, { PeriodNote, TileBody, TrustLine } from "./Tile";
import TileLook from "./TileLook";

export interface Edits {
  move: (id: string, to: number) => void;
  form: (id: string, form: Form) => void;
  step: (id: string, step: Grain) => void;
  size: (id: string, size: Size) => void;
  rows: (id: string, rows: number) => void;
  rename: (id: string, title: string) => void;
  order: (id: string, order: Order | "") => void;
  /** What to say of its chart, in the words of engine/dashboards/look.py. */
  look: (id: string, look: Record<string, unknown>) => void;
  remove: (tile: TileData) => void;
}

/** Tiles slide from their old places to their new ones when the order changes. */
function useTravel(order: string) {
  const box = useRef<HTMLUListElement>(null);
  const before = useRef(new Map<string, DOMRect>());
  useLayoutEffect(() => {
    const now = new Map<string, DOMRect>();
    box.current?.querySelectorAll<HTMLElement>("[data-tile]").forEach((el) => {
      const at = el.getBoundingClientRect();
      now.set(el.dataset.tile!, at);
      const was = before.current.get(el.dataset.tile!);
      if (!was || reducedMotion()) return;
      const [dx, dy] = [was.left - at.left, was.top - at.top];
      if (dx || dy) animate(el, [{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], TRAVEL_MS);
    });
    before.current = now;
  }, [order]);
  /** Where the tiles stand right now; to be called just before the order changes. */
  const remember = () => {
    before.current = new Map(
      [...(box.current?.querySelectorAll<HTMLElement>("[data-tile]") ?? [])].map((el) => [el.dataset.tile!, el.getBoundingClientRect()]),
    );
  };
  return { box, remember };
}

/**
 * How many of `columns` each tile takes. The last tile of a row takes what the
 * others leave, so a row has no hole in it.
 */
export function spans(sizes: Size[], columns: number): number[] {
  const out: number[] = [];
  let left = columns;
  for (const size of sizes) {
    const span = size === "wide" ? 2 : 1;
    if (span > left) {
      out[out.length - 1] += left;
      left = columns;
    }
    out.push(span);
    left = left - span || columns;
  }
  if (out.length && left < columns) out[out.length - 1] += left;
  return out;
}

/**
 * How many sixths of the page each tile takes. Two wide ones that follow each
 * other share a row, so that neither is stretched across all of it.
 */
export function sixths(sizes: Size[]): number[] {
  const out = spans(sizes, 3).map((n) => n * 2);
  for (let i = 0; i + 1 < out.length; i++)
    if (sizes[i] === "wide" && sizes[i + 1] === "wide" && out[i] === 6 && out[i + 1] === 6) out[i] = out[++i] = 3;
  return out;
}

interface Drag {
  id: string;
  x: number;
  y: number;
  dx: number;
  dy: number;
  /** The tile under the pointer, and on which side of it the dragged one lands. */
  over: string | null;
  after: boolean;
}

const ROW_CHOICES = [5, 10, 20];
/** As many as the server gives a tile. */
const ALL_ROWS = 500;

const EDGE = 80;

/** Dragging by the handle, with a finger or a mouse. The buttons do the same without either. */
function useDrag(tiles: TileData[], move: (id: string, to: number) => void) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const start = (e: PointerEvent<HTMLElement>, id: string) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture?.(e.pointerId);
    setDrag({ id, x: e.clientX, y: e.clientY + window.scrollY, dx: 0, dy: 0, over: null, after: false });
  };
  const go = (e: PointerEvent<HTMLElement>) => {
    if (!drag) return;
    if (e.clientY < EDGE) window.scrollBy(0, -14);
    else if (e.clientY > window.innerHeight - EDGE - 60) window.scrollBy(0, 14);
    const under = document
      .elementsFromPoint(e.clientX, e.clientY)
      .map((el) => el.closest<HTMLElement>("[data-tile]"))
      .find((el) => el && el.dataset.tile !== drag.id);
    let after = false;
    if (under) {
      const r = under.getBoundingClientRect();
      after = e.clientX > r.left + r.width / 2;
      // One tile per row: above or below is the only question.
      if (r.width > window.innerWidth * 0.7) after = e.clientY > r.top + r.height / 2;
    }
    setDrag({ ...drag, dx: e.clientX - drag.x, dy: e.clientY + window.scrollY - drag.y, over: under?.dataset.tile ?? null, after });
  };
  const end = () => {
    if (!drag) return;
    setDrag(null);
    if (!drag.over) return;
    const rest = tiles.filter((x) => x.id !== drag.id);
    const to = rest.findIndex((x) => x.id === drag.over) + (drag.after ? 1 : 0);
    if (to !== tiles.findIndex((x) => x.id === drag.id)) move(drag.id, to);
  };
  return { drag, start, go, end, stop: () => setDrag(null) };
}

/** What a tile is called in a sentence about it; a note or a picture may have no name of its own. */
export const tileName = (tile: TileData, t: ReturnType<typeof useCopy>["t"]) =>
  tile.title || t(tile.image ? "tile.a_picture" : tile.form === "text" ? "tile.a_note" : "form.figure");

function EditedName({ tile, rename }: { tile: TileData; rename: Edits["rename"] }) {
  const { t } = useCopy();
  const [name, setName] = useState(tile.title);
  useEffect(() => setName(tile.title), [tile.title]);
  const save = () => {
    const next = name.trim();
    if (next !== tile.title) rename(tile.id, next);
  };
  return (
    <input
      className="sv-tile-name"
      aria-label={t("tile.name")}
      value={name}
      placeholder={tile.title ? undefined : tileName(tile, t)}
      // As long as the server takes a name.
      maxLength={200}
      onChange={(e) => setName(e.target.value)}
      onBlur={save}
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur();
        if (e.key === "Escape") setName(tile.title);
      }}
    />
  );
}

const OTHER = "other";

function EditedTile({ tile, at, total, edits, handle, editor }: { tile: TileData; at: number; total: number; edits: Edits; handle: ReactNode; editor?: string | null }) {
  const { locale, t } = useCopy();
  const [sure, setSure] = useState(false);
  const [look, setLook] = useState(false);
  const title = tileName(tile, t);
  return (
    <article className="sv-tile" style={surface(tile.background)}>
      <div className="sv-tile-head">
        {handle}
        <EditedName tile={tile} rename={edits.rename} />
      </div>
      <div className="sv-tile-tools">
        {tile.forms.length > 1 && (
          <label>
            <span className="sv-sr">{t("tile.form")}</span>
            <select
              className="sv-btn sv-btn-row"
              value={tile.made && !tile.made.usual ? OTHER : tile.form}
              onChange={(e) => edits.form(tile.id, e.target.value as Form)}
            >
              {/* Picked in the engineer view: it is what the tile is now, until something here is chosen instead. */}
              {tile.made && !tile.made.usual && (
                <option value={OTHER} disabled>
                  {t(`chart_type.${tile.made.chart_type}` as StringId)}
                </option>
              )}
              {tile.forms.map((f) => (
                <option key={f} value={f}>
                  {t(`form.${f}`)}
                </option>
              ))}
            </select>
          </label>
        )}
        {(tile.steps?.length ?? 0) > 1 && (
          <label>
            <span className="sv-sr">{t("tile.step")}</span>
            <select className="sv-btn sv-btn-row" value={tile.step ?? ""} onChange={(e) => edits.step(tile.id, e.target.value as Grain)}>
              {tile.steps!.map((s) => (
                <option key={s} value={s}>
                  {t(`step.${s}`)}
                </option>
              ))}
            </select>
          </label>
        )}
        {/* A pie and bars over time have no rows to choose between. */}
        {(tile.form === "bars" ? (tile.bar_count ?? 0) : tile.form === "table" ? (tile.table?.row_count ?? 0) : 0) > ROW_CHOICES[0] && (
          <label>
            <span className="sv-sr">{t("tile.rows")}</span>
            <select className="sv-btn sv-btn-row" value={tile.rows ?? 0} onChange={(e) => edits.rows(tile.id, Number(e.target.value))}>
              <option value={0}>{t("tile.rows_auto")}</option>
              {[...new Set([...ROW_CHOICES, ...(tile.rows && tile.rows < ALL_ROWS ? [tile.rows] : [])])]
                .sort((a, b) => a - b)
                .map((n) => (
                  <option key={n} value={n}>
                    {t("tile.rows_some", { count: n })}
                  </option>
                ))}
              <option value={ALL_ROWS}>{t("tile.rows_all")}</option>
            </select>
          </label>
        )}
        {!!tile.orders?.length && (
          <label>
            <span className="sv-sr">{t("tile.order")}</span>
            <select className="sv-btn sv-btn-row" value={tile.order ?? ""} onChange={(e) => edits.order(tile.id, e.target.value as Order | "")}>
              <option value="">{t("tile.order_own")}</option>
              {tile.orders.map((o) => (
                <option key={o} value={o}>
                  {t(`tile.order_${o}`)}
                </option>
              ))}
            </select>
          </label>
        )}
        {(coloured(tile, locale).length > 0 || (!!tile.form && !UNSIZED.includes(tile.form) && tile.source !== "sql")) && (
          <Button small aria-expanded={look} onClick={() => setLook(!look)}>
            {t("tile.look")}
          </Button>
        )}
        <label className="sv-tile-size">
          <span className="sv-sr">{t("tile.size")}</span>
          <select className="sv-btn sv-btn-row" value={tile.size} onChange={(e) => edits.size(tile.id, e.target.value as Size)}>
            <option value="small">{t("tile.small")}</option>
            <option value="wide">{t("tile.wide")}</option>
          </select>
        </label>
        <div className="sv-tile-acts">
        <Button small disabled={at === 0} data-move="-1" aria-label={t("tile.earlier_named", { title })} onClick={() => edits.move(tile.id, at - 1)}>
          ←
        </Button>
        <Button small disabled={at === total - 1} data-move="1" aria-label={t("tile.later_named", { title })} onClick={() => edits.move(tile.id, at + 1)}>
          →
        </Button>
        <Button
          small
          kind="quiet"
          aria-label={sure ? undefined : t("tile.remove_named", { title })}
          onBlur={() => setSure(false)}
          onClick={() => (tile.source === "answer" || sure ? edits.remove(tile) : setSure(true))}
        >
          {t(sure ? "tile.remove_sure" : "tile.remove")}
        </Button>
        {editor && (
          <ButtonLink small kind="quiet" href={editor} aria-label={t("tile.engineer_named", { title })}>
            {t("dash.engineer")}
          </ButtonLink>
        )}
        </div>
      </div>
      {look && <TileLook tile={tile} change={edits.look} />}
      <PeriodNote tile={tile} />
      <TileBody tile={tile} />
      <div className="sv-tile-foot">
        <TrustLine tile={tile} />
      </div>
    </article>
  );
}

interface Props {
  tiles: TileData[];
  /** Given while the dashboard is being changed. */
  edits?: Edits | null;
  /** Less in each tile: the front page has more than the dashboard to show. */
  plain?: boolean;
  /** Tiles lead to their answers. */
  links?: boolean;
  /** Where the engineer view edits a tile, for those who may open it; shown while the dashboard is being changed. */
  editor?: ((tile: TileData) => string) | null;
  /** Stands last, as wide as a tile. */
  children?: ReactNode;
}

export default function TileGrid({ tiles, edits, plain, links, editor, children }: Props) {
  const { t } = useCopy();
  const { box, remember } = useTravel(tiles.map((x) => `${x.id}${x.size}`).join());
  const pressed = useRef<{ id: string; way: string } | null>(null);
  const move = (id: string, to: number) => {
    remember();
    edits?.move(id, to);
  };
  const { drag, start, go, end, stop } = useDrag(tiles, move);

  // Moving a tile in the page takes the keyboard off the button that moved it.
  useEffect(() => {
    const was = pressed.current;
    if (!was) return;
    pressed.current = null;
    const buttons = [...(box.current?.querySelectorAll<HTMLButtonElement>(`[data-tile="${was.id}"] [data-move]`) ?? [])];
    (buttons.find((b) => b.dataset.move === was.way && !b.disabled) ?? buttons.find((b) => !b.disabled))?.focus();
  });

  // While a tile is being changed its width is the one chosen for it.
  const sizes = tiles.map((x): Size => (x.form === "text" && !x.image ? "wide" : x.size));
  const [six, two] = [sixths(sizes), spans(sizes, 2)];
  return (
    <ul className={`sv-grid-tiles${edits ? " sv-editing" : ""}`} ref={box}>
      {tiles.map((tile, i) => {
        const dragged = drag?.id === tile.id;
        const mark = drag?.over === tile.id ? (drag.after ? " sv-drop-after" : " sv-drop-before") : "";
        return (
          <li
            key={tile.id}
            data-tile={tile.id}
            className={`sv-cell-${sizes[i]}${dragged ? " sv-dragged" : ""}${mark}`}
            style={
              dragged
                ? // Small enough to see where it is about to land.
                  { transform: `translate(${drag.dx}px, ${drag.dy}px) scale(0.5)` }
                : edits
                  ? undefined
                  : ({ "--six": six[i], "--two": two[i] } as CSSProperties)
            }
            onClickCapture={(e) => {
              const way = (e.target as HTMLElement).closest<HTMLElement>("[data-move]")?.dataset.move;
              if (way) pressed.current = { id: tile.id, way };
            }}
          >
            {edits ? (
              <EditedTile
                tile={tile}
                at={i}
                total={tiles.length}
                edits={{ ...edits, move }}
                editor={editor?.(tile)}
                handle={
                  <span
                    className="sv-grip"
                    title={t("tile.drag")}
                    onPointerDown={(e) => start(e, tile.id)}
                    onPointerMove={go}
                    onPointerUp={end}
                    onPointerCancel={stop}
                  />
                }
              />
            ) : (
              <Tile
                tile={tile}
                plain={plain}
                href={links && tile.answer && tile.problem !== "deleted" ? `/simple/a/${encodeURIComponent(tile.answer)}` : null}
              />
            )}
          </li>
        );
      })}
      {children && <li className="sv-cell-small">{children}</li>}
    </ul>
  );
}

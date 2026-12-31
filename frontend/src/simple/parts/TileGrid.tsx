import { useContext, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type MouseEvent, type PointerEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { BarContext, useCopy } from "../context";
import { madeSize, type Grain, type Height, type Order, type Size, type Tile as TileData, type Way, wayName, type Width } from "../dashboards";
import { sixths, spans, twelfths, type Place } from "../../dashboardFlow";
import type { StringId } from "../strings";
import { counted } from "../tileLook";
import { animate, reducedMotion, TRAVEL_MS, useMedia } from "../motion";
import { Choose } from "../../charts/Held";
import HowMany from "../../charts/HowMany";
import { surface } from "../../charts/style";
import Button from "./Button";
import Cross from "./Cross";
import GrowingName from "./GrowingName";
import { placesNow, STACKED, usePlacing, type Places } from "./placing";
import Tile, { PeriodNote, TileBody, TileNotes, TrustLine } from "./Tile";
import TileLook from "./TileLook";

export interface Edits {
  /** To another number in the reading order of its page. `shown` is where the screen has everything, on a page nobody has arranged. */
  move: (id: string, to: number, shown?: Places) => void;
  /** To another place or size in the grid; `now` is where everything stands then. */
  place: (id: string, to: Partial<Place>, now: Places, shown?: Places) => void;
  form: (id: string, way: Way) => void;
  step: (id: string, step: Grain) => void;
  size: (id: string, size: Width, shown?: Places) => void;
  height: (id: string, height: Height) => void;
  /** To another page, where the dashboard has several. */
  page: (id: string, page: string) => void;
  /** What a tile that is a text says. */
  text: (id: string, text: string) => void;
  rows: (id: string, rows: number) => void;
  along: (id: string, along: number) => void;
  rest: (id: string, rest: "together" | "out") => void;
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
    // It takes the place of the tile under the pointer: one it comes from in front of moves back, and one it comes from behind moves on.
    const [from, to] = [drag.id, under?.dataset.tile].map((id) => tiles.findIndex((x) => x.id === id));
    setDrag({ ...drag, dx: e.clientX - drag.x, dy: e.clientY + window.scrollY - drag.y, over: under?.dataset.tile ?? null, after: to > from });
  };
  const end = () => {
    if (!drag) return;
    setDrag(null);
    if (!drag.over) return;
    const to = tiles.findIndex((x) => x.id === drag.over);
    if (to >= 0) move(drag.id, to);
  };
  return { drag, start, go, end, stop: () => setDrag(null) };
}

/** What a tile is called in a sentence about it; a note or a picture may have no name of its own. */
export const tileName = (tile: TileData, t: ReturnType<typeof useCopy>["t"]) =>
  tile.title || t(tile.image ? "tile.a_picture" : tile.filter ? "tile.a_filter" : tile.form === "text" ? "tile.a_note" : "form.figure");

function EditedText({ tile, save }: { tile: TileData; save: (text: string) => void }) {
  const { t } = useCopy();
  const [text, setText] = useState(tile.text ?? "");
  useEffect(() => setText(tile.text ?? ""), [tile.text]);
  return (
    <textarea
      className="sv-tile-words"
      aria-label={t("tile.a_note")}
      rows={Math.min(12, Math.max(3, text.split("\n").length + 1))}
      maxLength={5000}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        const next = text.trim();
        if (!next) setText(tile.text ?? "");
        else if (next !== tile.text) save(next);
      }}
    />
  );
}

const OTHER = "other";

/** Where the tools of a tile stand at the bottom of the screen, with the tile over them: a finger, or a narrow page. */
const SHEET = "(max-width: 1000px), (pointer: coarse)";

/** How wide the box is beside its tile. */
const PANEL = 420;

interface Editing {
  tile: TileData;
  at: number;
  total: number;
  edits: Edits;
  colours?: string[];
  editor?: string | null;
  arranged?: boolean;
  pages?: { id: string; name: string }[];
  close: () => void;
}

/** Everything that can be changed on one tile. The tile itself stays in sight, and shows each change as it is made. */
function Tools({ tile, at, total, edits, editor, colours, arranged, pages, close }: Editing) {
  const { locale, t } = useCopy();
  const slot = useContext(BarContext);
  const sheet = useMedia(SHEET) && !!slot;
  const [beside, setBeside] = useState<number | null>(null);
  const [sure, setSure] = useState(false);
  const [below, setBelow] = useState([false, false]);
  const panel = useRef<HTMLElement>(null);
  const title = tileName(tile, t);
  const count = counted(tile, locale);
  // Picked in the engineer view and no choice here: it is what the tile is now, until something here is chosen instead.
  const other = !!tile.made && !tile.made.usual && (tile.way ?? tile.form) === tile.form;
  useLayoutEffect(() => {
    // The arrows point where the tile goes: beside it, or above and under it.
    const own = document.querySelector<HTMLElement>(`[data-tile="${CSS.escape(tile.id)}"]`);
    const elsewhere = (el: Element | null | undefined) => el instanceof HTMLElement && !!own && el.offsetTop !== own.offsetTop;
    const now = [elsewhere(own?.previousElementSibling), elsewhere(own?.nextElementSibling)];
    if (now.some((x, i) => x !== below[i])) setBelow(now);
  });
  // On a wide screen the box stands beside its tile, as high as the screen, and the page stays where it is.
  useLayoutEffect(() => {
    const own = document.querySelector<HTMLElement>(`[data-tile="${CSS.escape(tile.id)}"]`)?.getBoundingClientRect();
    if (sheet || !slot || !own?.width) return setBeside(null);
    const [page, wide] = [document.documentElement.clientWidth, PANEL + 16];
    setBeside(own.right + wide <= page ? own.right + 8 : own.left - wide >= 0 ? own.left - PANEL - 8 : page - wide);
  }, [sheet, slot, tile.id]);
  useEffect(() => {
    if (beside !== null) return;
    if (sheet) document.querySelector(`[data-tile="${CSS.escape(tile.id)}"]`)?.scrollIntoView?.({ block: "start", behavior: reducedMotion() ? "auto" : "smooth" });
    else panel.current?.scrollIntoView?.({ block: "nearest", behavior: reducedMotion() ? "auto" : "smooth" });
  }, [sheet, beside, tile.id]);
  const box = (
    <section
      ref={panel}
      className={`sv-tile-panel${sheet ? " sv-tile-sheet" : beside !== null ? " sv-tile-beside" : ""}`}
      style={beside !== null && !sheet ? { left: beside, width: PANEL } : undefined}
      data-panel={tile.id}
      aria-label={t("tile.look_named", { title })}
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.key === "Escape" && close()}
    >
      <div className="sv-tile-acts">
        <Button small disabled={at === 0} data-move="-1" aria-label={t("tile.earlier_named", { title })} onClick={() => edits.move(tile.id, at - 1)}>
          {below[0] || (at === 0 && below[1]) ? "↑" : "←"}
        </Button>
        <Button small disabled={at === total - 1} data-move="1" aria-label={t("tile.later_named", { title })} onClick={() => edits.move(tile.id, at + 1)}>
          {below[1] || (at === total - 1 && below[0]) ? "↓" : "→"}
        </Button>
        {at > 1 && (
          <Button small data-move="0" aria-label={t("tile.first_named", { title })} onClick={() => edits.move(tile.id, 0)}>
            {t("tile.first")}
          </Button>
        )}
        <Button
          small
          kind="quiet"
          aria-label={sure ? undefined : t("tile.remove_named", { title })}
          onBlur={() => setSure(false)}
          onClick={() => (tile.source === "answer" || sure ? edits.remove(tile) : setSure(true))}
        >
          {t(sure ? "tile.remove_sure" : "tile.remove")}
        </Button>
        <button type="button" className="sv-close" aria-label={t("action.close")} onClick={close}>
          <Cross />
        </button>
      </div>
      <div className="sv-tile-look">
        {tile.forms.length > 1 && (
          <label>
            <span className="sv-tile-look-of">{t("tile.form")}</span>
            <Choose
              className="sv-btn sv-btn-row"
              value={other ? OTHER : (tile.way ?? tile.form)}
              onChange={(e) => edits.form(tile.id, e.target.value as Way)}
            >
              {other && (
                <option value={OTHER} disabled>
                  {t(`chart_type.${tile.made!.chart_type}` as StringId)}
                </option>
              )}
              {tile.forms.map((f) => (
                <option key={f} value={f}>
                  {wayName(f, t, tile.forms)}
                </option>
              ))}
            </Choose>
          </label>
        )}
        {(tile.steps?.length ?? 0) > 1 && (
          <label>
            <span className="sv-tile-look-of">{t("tile.step")}</span>
            <Choose className="sv-btn sv-btn-row" value={tile.step ?? ""} onChange={(e) => edits.step(tile.id, e.target.value as Grain)}>
              {tile.steps!.map((s) => (
                <option key={s} value={s}>
                  {t(`step.${s}`)}
                </option>
              ))}
            </Choose>
          </label>
        )}
        {count && count.total > 1 && (
          <HowMany
            label={t(`tile.${count.of}`)}
            labelClass="sv-tile-look-of"
            className="sv-btn sv-btn-row"
            value={count.chosen}
            total={count.total}
            auto={t("tile.auto")}
            some={(n) => t(n === 1 ? `tile.${count.of}_1` : `tile.${count.of}_some`, { count: n })}
            all={t(`tile.${count.of}_all`, { count: count.total })}
            onChange={(n) => edits.rows(tile.id, n)}
          />
        )}
        <TileLook tile={tile} colours={colours} change={edits.look} edits={edits} editor={editor} title={title} arranged={arranged} pages={pages} />
      </div>
    </section>
  );
  return slot && (sheet || beside !== null) ? createPortal(box, slot) : box;
}

const CONTROLS = "a, button, input, select, textarea, label";

function EditedTile({ handle, open, toggle, fit, ...editing }: Omit<Editing, "close"> & { handle: ReactNode; open: boolean; toggle: () => void; fit?: boolean }) {
  const { t } = useCopy();
  const { tile, edits } = editing;
  const button = useRef<HTMLButtonElement>(null);
  const close = () => {
    toggle();
    button.current?.focus();
  };
  // A tap on the tile is for changing it, as a press on it elsewhere opens its answer.
  const press = (e: MouseEvent<HTMLElement>) => {
    if (!open && !(e.target as HTMLElement).closest(CONTROLS) && !window.getSelection?.()?.toString()) toggle();
  };
  return (
    <>
      <article className={`sv-tile${open ? " sv-chosen" : ""}`} style={surface(tile.background)} onClick={press}>
        <div className="sv-tile-head">
          {handle}
          <GrowingName
            className="sv-tile-name"
            label={t("tile.name")}
            name={tile.title}
            placeholder={tile.title ? undefined : tileName(tile, t)}
            // As long as the server takes a name.
            maxLength={200}
            empty
            save={(title) => edits.rename(tile.id, title)}
          />
          <Button ref={button} small aria-expanded={open} aria-label={t("tile.look_named", { title: tileName(tile, t) })} onClick={toggle}>
            {t("tile.look")}
          </Button>
        </div>
        <PeriodNote tile={tile} />
        <div className="sv-tile-body">
          {tile.form === "text" && !tile.image && !tile.filter && tile.source === "sql" ? <EditedText tile={tile} save={(text) => edits.text(tile.id, text)} /> : <TileBody tile={tile} fit={fit} />}
        </div>
        <div className="sv-tile-foot">
          <TileNotes tile={tile} />
          <TrustLine tile={tile} quiet />
        </div>
      </article>
      {open && <Tools {...editing} close={close} />}
    </>
  );
}

interface Props {
  tiles: TileData[];
  /** Given while the dashboard is being changed. */
  edits?: Edits | null;
  /** Colours somebody has mixed for a tile of the page. */
  colours?: string[];
  /** Less in each tile: the front page has more than the dashboard to show. */
  plain?: boolean;
  /** The page says once for all of them that they are checked. */
  quiet?: boolean;
  /** Tiles lead to their answers. */
  links?: boolean;
  /** Where the engineer view edits a tile, for those who may open it; shown while the dashboard is being changed. */
  editor?: ((tile: TileData) => string) | null;
  /** Somebody has decided where each tile stands and how large it is. */
  arranged?: boolean;
  /** The dashboard's pages, for moving a tile to another one. */
  pages?: { id: string; name: string }[];
  /** Stands last, as wide as a tile. */
  children?: ReactNode;
}

export default function TileGrid({ tiles, edits, colours, plain, quiet = plain, links, editor, arranged = false, pages, children }: Props) {
  const { t } = useCopy();
  const { box, remember } = useTravel(tiles.map((x) => `${x.id}${x.size}${arranged && x.place ? Object.values(x.place).join() : ""}`).join(";"));
  const pressed = useRef<{ id: string; way: string; top: number } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const stacked = useMedia(STACKED);
  /** Where the screen has the tiles, to go with a change to a page nobody has arranged. A narrow one has no such places. */
  const shown = () => (arranged || stacked ? undefined : placesNow(box.current, tiles, false));
  const move = (id: string, to: number) => {
    remember();
    edits?.move(id, to, shown());
  };
  const { drag, start, go, end, stop } = useDrag(tiles, move);
  const placing = usePlacing(box, tiles, arranged, (kind, id, to, was, now) => {
    edits?.place(id, kind === "move" ? { x: to.x, y: to.y } : { w: to.w, h: to.h }, now, arranged ? undefined : was);
  });
  const { gesture } = placing;
  // On a wide screen each stands where it was put. While one is dragged, where it would be put.
  const fixed: Places | null = stacked ? null : (gesture?.now ?? (arranged && tiles.every((x) => x.place) ? Object.fromEntries(tiles.map((x) => [x.id, x.place!])) : null));

  // Moving a tile in the page takes the keyboard off the button that moved it.
  useEffect(() => {
    const was = pressed.current;
    if (!was) return;
    pressed.current = null;
    const buttons = [...document.querySelectorAll<HTMLButtonElement>(`[data-panel="${CSS.escape(was.id)}"] [data-move]`)];
    const next = buttons.find((b) => b.dataset.move === was.way && !b.disabled) ?? buttons.find((b) => !b.disabled);
    next?.focus({ preventScroll: true });
    // The page goes along with the tile, so that the next press is on the same button.
    const moved = next ? next.getBoundingClientRect().top - was.top : 0;
    if (Math.abs(moved) > 1) window.scrollBy?.(0, moved);
  });

  const sizes = tiles.map(madeSize);
  const [six, two] = [sixths(sizes), spans(sizes, 2)];
  const all: Size[] = children && !edits ? [...sizes, "small"] : sizes;
  const [four, broad] = [twelfths(all, 4), twelfths(all, 6)];
  const styleOf = (tile: TileData, i: number): CSSProperties => {
    // Small enough to see where it is about to land.
    if (drag?.id === tile.id) return { transform: `translate(${drag.dx}px, ${drag.dy}px) scale(0.5)` };
    if (!fixed) return { "--six": six[i], "--two": two[i], "--four": four[i], "--broad": broad[i] } as CSSProperties;
    const { x, y, w, h } = fixed[tile.id];
    return { gridColumn: `${x} / span ${w}`, gridRow: `${y} / span ${h}` };
  };
  const last = children && <li className={edits ? "sv-cell-full sv-cell-add" : "sv-cell-small"} style={edits || fixed ? undefined : ({ "--four": four[tiles.length], "--broad": broad[tiles.length] } as CSSProperties)}>{children}</li>;
  return (
    <>
      <ul className={`sv-grid-tiles${edits ? " sv-editing" : ""}${fixed ? " sv-placed" : ""}`} ref={box}>
        {tiles.map((tile, i) => {
          const dragged = drag?.id === tile.id;
          const mark = drag?.over === tile.id ? (drag.after ? " sv-drop-after" : " sv-drop-before") : "";
          return (
            <li
              key={tile.id}
              data-tile={tile.id}
              className={`${fixed ? "" : `sv-cell-${sizes[i]}`}${dragged ? " sv-dragged" : ""}${gesture?.id === tile.id ? " sv-placing" : ""}${mark}`}
              style={styleOf(tile, i)}
              onClickCapture={(e) => {
                const button = (e.target as HTMLElement).closest<HTMLElement>("[data-move]");
                if (button) pressed.current = { id: tile.id, way: button.dataset.move!, top: button.getBoundingClientRect().top };
              }}
            >
              {edits ? (
                <EditedTile
                  tile={tile}
                  at={i}
                  total={tiles.length}
                  colours={colours}
                  edits={{ ...edits, move, size: (id, size) => edits.size(id, size, shown()) }}
                  editor={editor?.(tile)}
                  arranged={arranged}
                  pages={pages}
                  fit={!!fixed}
                  open={open === tile.id}
                  toggle={() => setOpen(open === tile.id ? null : tile.id)}
                  handle={
                    tile.locked && !stacked ? null : (
                      <span
                        className="sv-grip"
                        title={t("tile.drag")}
                        onPointerDown={(e) => (stacked ? start(e, tile.id) : placing.start("move", e, tile.id))}
                        onPointerMove={stacked ? go : placing.go}
                        onPointerUp={stacked ? end : placing.end}
                        onPointerCancel={stacked ? stop : placing.stop}
                      />
                    )
                  }
                />
              ) : (
                <Tile
                  tile={tile}
                  plain={plain}
                  quiet={quiet}
                  fit={!!fixed}
                  href={links && tile.answer && tile.problem !== "deleted" ? `/simple/a/${encodeURIComponent(tile.answer)}` : null}
                />
              )}
              {edits && !stacked && !tile.locked && (
                <span
                  className="sv-corner"
                  title={t("tile.drag_size")}
                  onPointerDown={(e) => placing.start("resize", e, tile.id)}
                  onPointerMove={placing.go}
                  onPointerUp={placing.end}
                  onPointerCancel={placing.stop}
                />
              )}
            </li>
          );
        })}
        {!fixed && last}
      </ul>
      {/* Under what has places, and in the way of none of it. */}
      {fixed && last && <ul className={`sv-grid-tiles sv-grid-last${edits ? " sv-editing" : ""}`}>{last}</ul>}
    </>
  );
}

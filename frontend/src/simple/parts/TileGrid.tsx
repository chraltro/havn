import { useContext, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type MouseEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { usePanel } from "../boards/context";
import { mosaic } from "../boards/mosaic";
import { before as wordsBefore, tones } from "../boards/tones";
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
import HoldMenu, { HoldTools } from "./HoldMenu";
import { inOrder, useLift, type Arrangement } from "./lift";
import { byPlace, placesNow, STACKED, stylesAt, useResizing, type Places } from "./placing";
import Tile, { PeriodNote, TileBody, TileNotes, TrustLine } from "./Tile";
import TileLook from "./TileLook";

export interface Edits {
  /** To another number in the reading order of its page. `shown` is where the screen has everything, on a page nobody has arranged. */
  move: (id: string, to: number, shown?: Places) => unknown;
  /** To another place or size in the grid; `now` is where everything stands then. */
  place: (id: string, to: Partial<Place>, now: Places, shown?: Places) => unknown;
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

interface Spot {
  left: number;
  top: number;
}

/** Where it is seen in the page, however far down the page is scrolled. */
function spotOf(el: HTMLElement): Spot {
  const { left, top } = el.getBoundingClientRect();
  return { left, top: top + window.scrollY };
}

/** Tiles slide from their old places to their new ones when the order changes. */
function useTravel(order: string) {
  const box = useRef<HTMLUListElement>(null);
  const before = useRef(new Map<string, Spot>());
  useLayoutEffect(() => {
    const now = new Map<string, Spot>();
    box.current?.querySelectorAll<HTMLElement>("[data-tile]").forEach((el) => {
      const at = spotOf(el);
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
      [...(box.current?.querySelectorAll<HTMLElement>("[data-tile]") ?? [])].map((el) => [el.dataset.tile!, spotOf(el)]),
    );
  };
  return { box, remember };
}

/** What can be done with a tile by holding it, on a page that is not being changed otherwise. */
export interface Holding extends Pick<Edits, "move" | "place" | "remove"> {
  /** What the menu calls taking it away. */
  removing: string;
  /** Opens the rest of what can be changed. */
  edit?: () => void;
  /** Each tile shows a grip and a way to take it off. */
  shown?: boolean;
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
  // Whoever opened it has the keyboard on the button still. In a name somebody types, Escape is for the name.
  const shut = useRef(close);
  shut.current = close;
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const at = e.target as HTMLElement;
      if (e.key === "Escape" && !e.defaultPrevented && (panel.current?.contains(at) || !at.closest?.("input, textarea, select, [role=dialog], [role=menu]"))) shut.current();
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, []);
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
  /** Given to whoever may move and take away tiles where they stand. */
  hold?: Holding | null;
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
  /** The dashboard has a ground of its own, which its tiles stand on. */
  themed?: boolean;
  /** Stands last, as wide as a tile. */
  children?: ReactNode;
}

/** The columns a board has, by how wide it is. */
const COLUMNS = [2, 3, 4];

export default function TileGrid({ tiles, edits, hold, colours, plain, quiet = plain, links, editor, arranged = false, pages, themed = false, children }: Props) {
  const fields = !!usePanel() && !edits;
  const { t } = useCopy();
  const laid = tiles.map((x) => `${x.id}${x.size}${arranged && x.place ? Object.values(x.place).join() : ""}`).join(";");
  const { box, remember } = useTravel(laid);
  const pressed = useRef<{ id: string; way: string; top: number } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const stacked = useMedia(STACKED);
  /** Where the screen has the tiles, to go with a change to a page nobody has arranged. A narrow one has no such places. */
  const shown = () => (arranged || stacked ? undefined : placesNow(box.current, tiles, false));
  const move = (id: string, to: number) => {
    remember();
    edits?.move(id, to, shown());
  };
  const by = edits ?? hold;
  const resizing = useResizing(box, tiles, arranged, (id, to, was, now) => edits?.place(id, { w: to.w, h: to.h }, now, arranged ? undefined : was));
  const { gesture } = resizing;
  // On a wide screen each stands where it was put. While one is given another size, where it would be then.
  const fixed: Places | null = stacked ? null : (gesture?.now ?? (arranged && tiles.every((x) => x.place) ? Object.fromEntries(tiles.map((x) => [x.id, x.place!])) : null));
  const [menu, setMenu] = useState<{ tile: TileData; x: number; y: number } | null>(null);
  const flowOf = (order: TileData[]): Record<string, string>[] => {
    if (fields) {
      const cells = COLUMNS.map((n) => mosaic(order.map(madeSize), n, wordsBefore(order)));
      return order.map((_, i) => Object.fromEntries(COLUMNS.flatMap((n, c) => [[`--w${n}`, String(cells[c][i].w)], [`--h${n}`, String(cells[c][i].h)]])));
    }
    const sizes = order.map(madeSize);
    const all: Size[] = children && !edits ? [...sizes, "small"] : sizes;
    const [six, two, four, broad] = [sixths(sizes), spans(sizes, 2), twelfths(all, 4), twelfths(all, 6)];
    return all.map((_, i) => ({ "--six": String(six[i]), "--two": String(two[i]), "--four": String(four[i]), "--broad": String(broad[i]) }));
  };
  const byOrder = inOrder(
    stacked,
    tiles.map((x) => x.id),
    (order) => {
      const flow = flowOf(order.map((id) => tiles.find((x) => x.id === id)!));
      return Object.fromEntries(order.map((id, i) => [id, flow[i]]));
    },
    (id, order) => by?.move(id, order.indexOf(id)),
  );
  const flow = flowOf(tiles);
  useLift<unknown>({
    list: box,
    on: !!by,
    // A page nobody has arranged stays so when a tile is held and moved in it: the others flow round it.
    arrangement: (stacked || !(arranged || edits) ? byOrder : byPlace(tiles, arranged, (id, to, was, now) => by?.place(id, { x: to.x, y: to.y }, now, arranged ? undefined : was))) as Arrangement<unknown>,
    drawn: laid,
    resting: () => Object.fromEntries(tiles.map((x, i) => [x.id, fixed ? stylesAt(fixed[x.id]) : flow[i]])),
    classed: !!fixed,
    settle: remember,
    locked: (id) => !stacked && !!tiles.find((x) => x.id === id)?.locked,
    onHold: hold && !edits ? (id, x, y) => setMenu(id === null ? null : { tile: tiles.find((it) => it.id === id)!, x, y }) : undefined,
  });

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
  const grounds = fields ? tones(tiles, themed) : null;
  const styleOf = (tile: TileData, i: number): CSSProperties => {
    if (!fixed) return flow[i] as CSSProperties;
    const at = stylesAt(fixed[tile.id]);
    return { gridColumn: at["grid-column"], gridRow: at["grid-row"] };
  };
  const last = children && <li className={edits ? "sv-cell-full sv-cell-add" : "sv-cell-small"} style={edits || fixed ? undefined : (flow[tiles.length] as CSSProperties)}>{children}</li>;
  return (
    <>
      <ul data-holds={by ? "" : undefined} data-arranging={hold?.shown && !edits ? "" : undefined} className={`sv-grid-tiles${edits ? " sv-editing" : ""}${fields ? " hb-fields" : ""}${fixed ? " sv-placed" : ""}`} ref={box}>
        {tiles.map((tile, i) => {
          return (
            <li
              key={tile.id}
              data-tile={tile.id}
              className={`${fixed ? "" : `sv-cell-${sizes[i]}`}${gesture?.id === tile.id ? " sv-placing" : ""}`}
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
                    tile.locked && !stacked ? null : <span className="sv-grip" title={t("tile.drag")} />
                  }
                />
              ) : (
                <Tile
                  tile={tile}
                  plain={plain}
                  quiet={quiet}
                  fit={!!fixed}
                  tone={grounds?.[i]}
                  href={links && tile.answer && tile.problem !== "deleted" ? `/simple/a/${encodeURIComponent(tile.answer)}` : null}
                />
              )}
              {hold?.shown && !edits && (
                <HoldTools name={tileName(tile, t)} label={hold.removing} still={!stacked && tile.locked} remove={() => hold.remove(tile)} />
              )}
              {edits && !stacked && !tile.locked && (
                <span
                  className="sv-corner"
                  title={t("tile.drag_size")}
                  onPointerDown={(e) => resizing.start(e, tile.id)}
                  onPointerMove={resizing.go}
                  onPointerUp={resizing.end}
                  onPointerCancel={resizing.stop}
                />
              )}
            </li>
          );
        })}
        {!fixed && last}
      </ul>
      {/* Under what has places, and in the way of none of it. */}
      {hold && menu && (
        <HoldMenu
          x={menu.x}
          y={menu.y}
          label={tileName(menu.tile, t)}
          close={() => setMenu(null)}
          items={[hold.edit && !hold.shown && { label: t("hold.edit"), run: hold.edit }, { label: hold.removing, run: () => hold.remove(menu.tile), danger: true }]}
        />
      )}
      {fixed && last && <ul className={`sv-grid-tiles sv-grid-last${edits ? " sv-editing" : ""}`}>{last}</ul>}
    </>
  );
}

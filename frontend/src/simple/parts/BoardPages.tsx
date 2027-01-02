import { useState, type ReactNode } from "react";
import { BrandContext } from "../../charts/brand";
import { useCopy } from "../context";
import type { Dashboard, Tile } from "../dashboards";
import { useMedia } from "../motion";
import { hasBackground } from "../themes";
import { STACKED } from "./placing";
import TileGrid, { type Edits, type Holding } from "./TileGrid";

interface Props {
  board: Pick<Dashboard, "tiles" | "pages" | "arranged" | "own_colours" | "theme">;
  edits?: Edits | null;
  hold?: Holding | null;
  links?: boolean;
  plain?: boolean;
  quiet?: boolean;
  editor?: ((tile: Tile) => string) | null;
  /** The page that is open, for a caller that has to know; the parts keep it themselves otherwise. */
  page?: string | null;
  onPage?: (page: string) => void;
  children?: ReactNode;
}

/**
 * The tiles of a dashboard. With more than one page there is a tab for each on a wide screen; on a narrow one the pages
 * stand under each other, each under its name.
 */
export default function BoardPages(props: Props) {
  return (
    <BrandContext.Provider value={props.board.theme?.base ?? null}>
      <Pages {...props} />
    </BrandContext.Provider>
  );
}

function Pages({ board, page: asked, onPage, children, ...grid }: Props) {
  const { t } = useCopy();
  const stacked = useMedia(STACKED);
  const [own, setOwn] = useState<string | null>(null);
  const { tiles, arranged, own_colours: colours, pages = [] } = board;
  const show = { ...grid, arranged, colours, pages, themed: hasBackground(board.theme) };
  if (pages.length < 2) return <TileGrid {...show} tiles={tiles}>{children}</TileGrid>;
  const on = (id: string) => tiles.filter((x) => (x.page ?? pages[0].id) === id);
  if (stacked)
    return pages.map((p, i) => (
      <section key={p.id} className="sv-board-page" data-page={p.id}>
        <h2>{p.name}</h2>
        <TileGrid {...show} tiles={on(p.id)}>{i === pages.length - 1 && children}</TileGrid>
      </section>
    ));
  const open = pages.find((p) => p.id === (asked === undefined ? own : asked))?.id ?? pages[0].id;
  return (
    <>
      <nav className="sv-board-tabs sv-noprint" aria-label={t("dash.pages")}>
        {pages.map((p) => (
          <button key={p.id} type="button" aria-current={p.id === open ? "page" : undefined} onClick={() => (onPage ?? setOwn)(p.id)}>
            {p.name}
          </button>
        ))}
      </nav>
      <TileGrid key={open} {...show} tiles={on(open)}>{children}</TileGrid>
    </>
  );
}

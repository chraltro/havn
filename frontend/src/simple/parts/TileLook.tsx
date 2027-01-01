import { useState } from "react";
import { useBrand } from "../../charts/brand";
import { number } from "../../charts/format";
import { Choose, Tick } from "../../charts/Held";
import { oneEach, uses } from "../../charts/settings";
import type { SavedConfig } from "../../charts/SavedChart";
import { unsaid } from "../../charts/rounding";
import { seenThrough, usualText } from "../../charts/style";
import ColorField from "../../looks/ColorField";
import SeeThrough from "../../looks/SeeThrough";
import ValueColors from "../../looks/ValueColors";
import { useCopy } from "../context";
import { COLOURS, UNSIZED, VALUES_ON, colourChange, colourNow, colourShown, coloured, counted, lookOf } from "../tileLook";
import { columnLabel, type StringId } from "../strings";
import { HEIGHTS, WIDTHS, type Height, type Order, type Tile as TileData, type Width } from "../dashboards";
import Link from "./Link";
import HowMany from "../../charts/HowMany";

/** Whether any of its numbers can be written in kroner or thousands. Days cannot. */
const hasAmounts = (tile: TileData) => !!tile.chosen?.amounts || [tile, ...(tile.table?.columns ?? []).filter((c) => c.unit)].some((of) => unsaid(of.unit) === null);

interface Props {
  tile: TileData;
  /** Colours somebody has mixed for a tile of the page. */
  colours?: string[];
  change: (id: string, look: Record<string, unknown>) => void;
  edits: {
    along: (id: string, count: number) => void;
    rest: (id: string, rest: "together" | "out") => void;
    order: (id: string, order: Order | "") => void;
    height: (id: string, height: Height) => void;
    size: (id: string, size: Width) => void;
    page: (id: string, page: string) => void;
  };
  /** Where the engineer view edits the tile, for those who may open it. */
  editor?: string | null;
  title?: string;
  arranged?: boolean;
  pages?: { id: string; name: string }[];
}

const MIX = "+";
/** A height that is none of the named ones. */
const OWN = "own";
const named = <K extends string>(of: Record<K, number>, n: number): K | undefined => (Object.keys(of) as K[]).find((k) => of[k] === n);

/** Names that have a colour to choose before the others are asked for. */
const MANY = 8;

const SCALE_LOOK = {
  of: { className: "sv-tile-look-of" },
  select: { className: "sv-btn sv-btn-row" },
  button: { className: "sv-textlink sv-small" },
};

/** Whether the colours of a tile can follow its numbers: each mark has one of its own. */
function canFollow(tile: TileData): boolean {
  if (tile.problem || !tile.form) return false;
  if (tile.source === "sql") {
    const config = tile.config as SavedConfig | undefined;
    const { columns = [], rows = [] } = tile.result ?? {};
    return tile.form === "chart" && !!rows.length && oneEach(tile.chart_type ?? "", columns, rows, config?.columnEncoding, config?._visual?.readAs);
  }
  const several = !!tile.also?.length || !!tile.picture?.split || (tile.picture?.series.length ?? 1) > 1;
  return tile.way === "heatmap" || (["bars", "column", "pie"].includes(tile.form) && !several);
}

/** Which piece of the world a map shows and what its places are drawn as. */
function MapLook({ look, change }: { look: ReturnType<typeof lookOf>; change: (look: Record<string, unknown>) => void }) {
  const { t } = useCopy();
  const view = look?.mapView ?? "";
  const pick = (word: "map_view" | "map_by", now: string, all: readonly string[]) => (
    <label>
      <span className="sv-tile-look-of">{t(`look.${word}`)}</span>
      <Choose className="sv-btn sv-btn-row" value={now} onChange={(e) => change(e.target.value ? { [word]: e.target.value } : { auto: [word] })}>
        <option value="">{t(`look.${word}_usual`)}</option>
        {all.map((one) => (
          <option key={one} value={one}>
            {t(`look.${word}_${one}` as StringId)}
          </option>
        ))}
        {now && !all.includes(now) && <option value={now}>{now}</option>}
      </Choose>
    </label>
  );
  return (
    <>
      {pick("map_view", view, ["nordics", "europe", "north_america", "south_america", "asia", "africa", "oceania", "world"])}
      {pick("map_by", look?.mapBy ?? "", ["circles", "municipality", "region", "country", "continent"])}
      <label className="sv-check">
        <Tick checked={look?.mapNames !== false} onChange={(e) => change(e.target.checked ? { auto: ["map_names"] } : { map_names: false })} />
        <span>{t("look.map_names")}</span>
      </label>
    </>
  );
}

/** How large a tile is, what is in its chart, its colours and its numbers, set by hand. The engineer view has the rest, on the same widget. */
export default function TileLook({ tile, colours = [], change, edits, editor, title, arranged, pages }: Props) {
  const { locale, t } = useCopy();
  const brand = useBrand();
  const look = lookOf(tile);
  const follows = canFollow(tile);
  const scaled = follows && !!look?.valueColors;
  // Drawn as areas, a map has the shades of one colour. Colours that follow the numbers are nobody's own.
  const items = scaled ? [] : coloured(tile, locale).filter((i) => i.whole || !look?.mapBy || look.mapBy === "circles");
  const [mixing, setMixing] = useState<string | null>(null);
  const [every, setEvery] = useState(false);
  const count = counted(tile, locale);
  const place = arranged ? tile.place : undefined;
  const width = place ? (named(WIDTHS, place.w) ?? "") : tile.size;
  const height = place ? (named(HEIGHTS, place.h) ?? OWN) : (tile.height ?? null);
  // The largest ones and those with a colour of their own come first; the rest are a press away.
  const few = items.length > MANY + 3 ? items.filter((item, i) => i <= MANY || colourNow(look, item)) : items;
  // A chart with SQL of its own takes what its type has in the widget editor.
  const drawn = tile.source === "sql" && !tile.problem && tile.form === "chart" ? tile.chart_type : null;
  const mapped = (drawn ?? tile.way) === "map";
  const circles = mapped ? !look?.mapBy || look.mapBy === "circles" : !!drawn && uses(drawn, "through");
  const always = drawn === "hbar";
  const values = drawn ? uses(drawn, "labels") : tile.source !== "sql" && !!tile.form && VALUES_ON.includes(tile.form);
  const single = !tile.also?.length && (!!tile.picture?.split || (tile.picture?.series.length ?? 1) < 2);
  const keyed = drawn ? uses(drawn, "legendPlace") && !items.some((i) => i.whole) && items.length > 1 : tile.source !== "sql" && !!tile.form && !["figure", "table", "bars", "text"].includes(tile.form) && (!!tile.picture?.split || (tile.picture?.series.length ?? 1) > 1 || tile.form === "pie");
  const numbered = tile.source !== "sql" && !!tile.form && !["figure", "text"].includes(tile.form) && ((tile.value !== null && tile.value !== undefined) || !!tile.lead);
  const sized = !!drawn || (tile.source === "sql" ? tile.form === "table" && !tile.problem : !!tile.form && !UNSIZED.includes(tile.form));
  return (
    <>
      {count?.along && (
        <HowMany
          label={t("tile.along")}
          labelClass="sv-tile-look-of"
          className="sv-btn sv-btn-row"
          value={count.chosenAlong}
          total={count.along}
          auto={t("tile.auto")}
          some={(n) => t("tile.along_some", { count: n })}
          all={t("tile.along_all", { count: count.along })}
          onChange={(n) => edits.along(tile.id, n)}
        />
      )}
      {count?.rest && (
        <label>
          <span className="sv-tile-look-of">{t("tile.rest")}</span>
          <Choose className="sv-btn sv-btn-row" value={count.rest} onChange={(e) => edits.rest(tile.id, e.target.value as "together" | "out")}>
            <option value="together">{t("tile.rest_together")}</option>
            <option value="out">{t("tile.rest_out")}</option>
          </Choose>
        </label>
      )}
      {mapped && <MapLook look={look} change={(to) => change(tile.id, to)} />}
      {circles && (
        <SeeThrough locale={locale} value={seenThrough(look)} onChange={(transparent) => change(tile.id, { transparent })} />
      )}
      {!mapped && !!tile.orders?.length && (
        <label>
          <span className="sv-tile-look-of">{t("tile.order")}</span>
          <Choose className="sv-btn sv-btn-row" value={tile.order ?? ""} onChange={(e) => edits.order(tile.id, e.target.value as Order | "")}>
            <option value="">{t("tile.order_own")}</option>
            {tile.orders.map((o) => (
              <option key={o} value={o}>
                {t(`tile.order_${o}`)}
              </option>
            ))}
          </Choose>
        </label>
      )}
      {follows && (
        <ValueColors
          value={look?.valueColors}
          locale={locale}
          look={SCALE_LOOK}
          onChange={(to) => change(tile.id, to ? { scale: to } : { auto: ["scale"] })}
        />
      )}
      {(every ? items : few).map((item) => {
        const now = colourNow(look, item);
        const key = `${item.whole ? "*" : ""}${item.of}`;
        const name = t("look.colour_of", { name: item.whole ? t("look.whole") : item.label });
        const own = [...new Set([...(now && !COLOURS[now] ? [now] : []), ...colours])].filter((c) => !brand?.colors?.includes(c));
        const choose = (word: string) => change(tile.id, colourChange(tile, items, item, word));
        const colour = colourShown(tile, items, item, brand);
        return (
          <label className="sv-tile-look-colour" key={key}>
            <span className="sv-swatch" style={{ background: colour }} aria-hidden />
            <span className="sv-tile-look-of">{item.whole ? t("look.whole") : item.label}</span>
            <Choose
              className="sv-btn sv-btn-row"
              aria-label={name}
              value={mixing === key ? MIX : now}
              onChange={(e) => {
                setMixing(e.target.value === MIX ? key : null);
                if (e.target.value !== MIX) choose(e.target.value);
              }}
            >
              <option value="">{t("look.usual")}</option>
              {brand?.colors?.length ? (
                <optgroup label={brand.name ?? t("looks.colours")}>
                  {brand.colors.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </optgroup>
              ) : null}
              {Object.keys(COLOURS).map((word) => (
                <option key={word} value={word}>
                  {t(`colour.${word}` as StringId)}
                </option>
              ))}
              {own.map((c) => (
                <option key={c} value={c}>
                  {t("look.own", { colour: c.match(/#[0-9a-f]{6}/i)?.[0] ?? c })}
                </option>
              ))}
              <option value={MIX}>{t("look.mix")}</option>
            </Choose>
            {mixing === key && (
              <ColorField
                settled
                className="sv-mixer"
                locale={locale}
                aria-label={name}
                value={now.match(/#[0-9a-f]{6}/i)?.[0] ?? "#17907a"}
                begin
                onChange={(hex) => {
                  setMixing(null);
                  choose(hex);
                }}
              />
            )}
          </label>
        );
      })}
      {!every && few.length < items.length && (
        <button type="button" className="sv-textlink sv-small" onClick={() => setEvery(true)}>
          {t("table.more", { count: items.length - few.length })}
        </button>
      )}
      {keyed && (
        <label>
          <span className="sv-tile-look-of">{t("look.key")}</span>
          <Choose
            className="sv-btn sv-btn-row"
            value={look?.showLegend === false ? "none" : (look?.legendPosition ?? "")}
            onChange={(e) => change(tile.id, e.target.value === "none" ? { legend: false } : e.target.value ? { legend_at: e.target.value } : { auto: ["legend", "legend_at"] })}
          >
            <option value="">{t("look.key_usual")}</option>
            <option value="top">{t("look.key_top")}</option>
            <option value="right">{t("look.key_right")}</option>
            <option value="bottom">{t("look.key_bottom")}</option>
            <option value="left">{t("look.key_left")}</option>
            <option value="none">{t("look.key_none")}</option>
          </Choose>
        </label>
      )}
      {tile.source !== "sql" && tile.form === "table" && !!tile.table?.divides?.length && (
        <label>
          <span className="sv-tile-look-of">{t("look.subtotals")}</span>
          <Choose className="sv-btn sv-btn-row" value={tile.table.per?.by ?? ""} onChange={(e) => change(tile.id, e.target.value ? { subtotals: e.target.value } : { auto: ["subtotals"] })}>
            <option value="">{t("look.subtotals_none")}</option>
            {tile.table.divides.map((name) => (
              <option key={name} value={name}>
                {t("table.sum_per", { name: columnLabel(locale, name, tile.table!.columns.find((c) => c.name === name)?.label).toLowerCase() })}
              </option>
            ))}
          </Choose>
        </label>
      )}
      {numbered && (
        <label className="sv-check">
          <Tick checked={tile.look?.showFigure !== false} onChange={(e) => change(tile.id, e.target.checked ? { auto: ["figure"] } : { figure: false })} />
          <span>{t("look.figure")}</span>
        </label>
      )}
      {values && (
        <label className="sv-check">
          <Tick
            checked={always ? look?.showDataLabels !== false : !!look?.showDataLabels}
            onChange={(e) => change(tile.id, e.target.checked === always ? { auto: ["values"] } : { values: e.target.checked })}
          />
          <span>{t("look.values")}</span>
        </label>
      )}
      {sized && (
        <label>
          <span className="sv-tile-look-of">{t("look.text")}</span>
          <Choose
            className="sv-btn sv-btn-row"
            value={look?.textSize ?? ""}
            onChange={(e) => change(tile.id, e.target.value ? { text: e.target.value } : { auto: ["text"] })}
          >
            <option value="">{t("look.text_usual", { size: number(locale, Math.round(usualText() * 1.5) / 2) })}</option>
            <option value="small">{t("look.text_small")}</option>
            <option value="large">{t("look.text_large")}</option>
            <option value="huge">{t("look.text_huge")}</option>
            {typeof look?.textSize === "number" && <option value={look.textSize}>{`${look.textSize} pt`}</option>}
          </Choose>
        </label>
      )}
      {tile.source !== "sql" && hasAmounts(tile) && tile.form !== "text" && (
        <label>
          <span className="sv-tile-look-of">{t("look.amounts")}</span>
          <Choose
            className="sv-btn sv-btn-row"
            value={tile.chosen?.amounts ?? ""}
            onChange={(e) => change(tile.id, e.target.value ? { amounts: e.target.value } : { auto: ["amounts"] })}
          >
            <option value="">{tile.usual_amounts ? t("looks.amounts_company", { how: t(`look.amounts_${tile.usual_amounts}`) }) : t("look.amounts_whole")}</option>
            {tile.usual_amounts && <option value="whole">{t("look.amounts_whole")}</option>}
            <option value="ore">{t("look.amounts_ore")}</option>
            {single && <option value="thousand">{t("look.amounts_thousand")}</option>}
            {single && <option value="million">{t("look.amounts_million")}</option>}
          </Choose>
        </label>
      )}
      <label className="sv-tile-size">
        <span className="sv-tile-look-of">{t("tile.size")}</span>
        <Choose className="sv-btn sv-btn-row" value={width} onChange={(e) => edits.size(tile.id, e.target.value as Width)}>
          {!width && <option value="">{t("tile.own_size", { count: tile.place!.w, of: 24 })}</option>}
          <option value="quarter">{t("tile.quarter")}</option>
          <option value="small">{t("tile.small")}</option>
          <option value="half">{t("tile.half")}</option>
          <option value="wide">{t("tile.wide")}</option>
          <option value="full">{t("tile.full")}</option>
        </Choose>
      </label>
      {height !== null && (
        <label>
          <span className="sv-tile-look-of">{t("tile.height")}</span>
          <Choose className="sv-btn sv-btn-row" value={height} onChange={(e) => edits.height(tile.id, e.target.value as Height)}>
            {height === OWN && <option value={OWN}>{t("tile.own_height", { count: tile.place!.h })}</option>}
            <option value="low">{t("tile.low")}</option>
            <option value="">{t("tile.height_usual")}</option>
            <option value="high">{t("tile.high")}</option>
          </Choose>
        </label>
      )}
      {!!pages && pages.length > 1 && (
        <label>
          <span className="sv-tile-look-of">{t("tile.page")}</span>
          <Choose className="sv-btn sv-btn-row" value={tile.page ?? ""} onChange={(e) => edits.page(tile.id, e.target.value)}>
            {pages.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Choose>
        </label>
      )}
      {editor && (
        <p className="sv-small">
          {t("look.rest")}{" "}
          <Link className="sv-textlink" href={editor} aria-label={t("tile.engineer_named", { title: title ?? tile.title })}>
            {t("dash.engineer")}
          </Link>
        </p>
      )}
    </>
  );
}

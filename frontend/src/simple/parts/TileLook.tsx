import { useEffect, useRef, useState } from "react";
import { useCopy } from "../context";
import { COLOURS, UNSIZED, VALUES_ON, colourChange, colourNow, colourShown, coloured, counted } from "../tileLook";
import type { StringId } from "../strings";
import type { Height, Order, Size, Tile as TileData } from "../dashboards";
import Link from "./Link";
import HowMany from "../../charts/HowMany";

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
    size: (id: string, size: Size) => void;
  };
  /** Where the engineer view edits the tile, for those who may open it. */
  editor?: string | null;
  title?: string;
}

const MIX = "+";

/** Mixes a colour. It is sent when the browser's own colour field is closed, and not for every shade passed on the way. */
function Mixer({ name, from, done }: { name: string; from: string; done: (hex: string) => void }) {
  const field = useRef<HTMLInputElement>(null);
  const said = useRef(done);
  said.current = done;
  useEffect(() => {
    const el = field.current!;
    const settled = () => said.current(el.value);
    el.addEventListener("change", settled);
    el.focus();
    return () => el.removeEventListener("change", settled);
  }, []);
  return <input ref={field} type="color" className="sv-mixer" aria-label={name} defaultValue={from} />;
}

/** How large a tile is, what is in its chart, its colours and its numbers, set by hand. The engineer view has the rest, on the same widget. */
export default function TileLook({ tile, colours = [], change, edits, editor, title }: Props) {
  const { locale, t } = useCopy();
  const items = coloured(tile, locale);
  const [mixing, setMixing] = useState<string | null>(null);
  const count = counted(tile, locale);
  const values = !!tile.form && VALUES_ON.includes(tile.form) && tile.source !== "sql";
  const sized = !!tile.form && !UNSIZED.includes(tile.form) && tile.source !== "sql";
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
          <select className="sv-btn sv-btn-row" value={count.rest} onChange={(e) => edits.rest(tile.id, e.target.value as "together" | "out")}>
            <option value="together">{t("tile.rest_together")}</option>
            <option value="out">{t("tile.rest_out")}</option>
          </select>
        </label>
      )}
      {!!tile.orders?.length && (
        <label>
          <span className="sv-tile-look-of">{t("tile.order")}</span>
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
      {items.map((item) => {
        const now = colourNow(tile.look, item);
        const key = `${item.whole ? "*" : ""}${item.of}`;
        const name = t("look.colour_of", { name: item.whole ? t("look.whole") : item.label });
        const own = [...new Set([...(now && !COLOURS[now] ? [now] : []), ...colours])];
        const choose = (word: string) => change(tile.id, colourChange(tile, items, item, word));
        return (
          <label className="sv-tile-look-colour" key={key}>
            <span className="sv-swatch" style={{ background: colourShown(tile, items, item) }} aria-hidden />
            <span className="sv-tile-look-of">{item.whole ? t("look.whole") : item.label}</span>
            <select
              className="sv-btn sv-btn-row"
              aria-label={name}
              value={mixing === key ? MIX : now}
              onChange={(e) => {
                setMixing(e.target.value === MIX ? key : null);
                if (e.target.value !== MIX) choose(e.target.value);
              }}
            >
              <option value="">{t("look.usual")}</option>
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
            </select>
            {mixing === key && (
              <Mixer
                name={name}
                from={now.match(/#[0-9a-f]{6}/i)?.[0] ?? "#17907a"}
                done={(hex) => {
                  setMixing(null);
                  choose(hex);
                }}
              />
            )}
          </label>
        );
      })}
      {values && (
        <label className="sv-check">
          <input
            type="checkbox"
            checked={!!tile.look?.showDataLabels}
            onChange={(e) => change(tile.id, e.target.checked ? { values: true } : { auto: ["values"] })}
          />
          <span>{t("look.values")}</span>
        </label>
      )}
      {sized && (
        <label>
          <span className="sv-tile-look-of">{t("look.text")}</span>
          <select
            className="sv-btn sv-btn-row"
            value={tile.look?.textSize ?? ""}
            onChange={(e) => change(tile.id, e.target.value ? { text: e.target.value } : { auto: ["text"] })}
          >
            <option value="">{t("look.text_usual")}</option>
            <option value="small">{t("look.text_small")}</option>
            <option value="large">{t("look.text_large")}</option>
            <option value="huge">{t("look.text_huge")}</option>
          </select>
        </label>
      )}
      {tile.source !== "sql" && tile.unit !== "%" && tile.form !== "text" && (
        <label>
          <span className="sv-tile-look-of">{t("look.amounts")}</span>
          <select
            className="sv-btn sv-btn-row"
            value={tile.look?.amounts ?? ""}
            onChange={(e) => change(tile.id, e.target.value ? { amounts: e.target.value } : { auto: ["amounts"] })}
          >
            <option value="">{t("look.amounts_whole")}</option>
            <option value="ore">{t("look.amounts_ore")}</option>
            {!tile.also?.length && (!!tile.picture?.split || (tile.picture?.series.length ?? 1) < 2) && <option value="thousand">{t("look.amounts_thousand")}</option>}
          </select>
        </label>
      )}
      <label className="sv-tile-size">
        <span className="sv-tile-look-of">{t("tile.size")}</span>
        <select className="sv-btn sv-btn-row" value={tile.size} onChange={(e) => edits.size(tile.id, e.target.value as Size)}>
          <option value="small">{t("tile.small")}</option>
          <option value="wide">{t("tile.wide")}</option>
          <option value="full">{t("tile.full")}</option>
        </select>
      </label>
      {typeof tile.height === "string" && (
        <label>
          <span className="sv-tile-look-of">{t("tile.height")}</span>
          <select className="sv-btn sv-btn-row" value={tile.height} onChange={(e) => edits.height(tile.id, e.target.value as Height)}>
            <option value="low">{t("tile.low")}</option>
            <option value="">{t("tile.height_usual")}</option>
            <option value="high">{t("tile.high")}</option>
          </select>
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

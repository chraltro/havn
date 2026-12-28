import { useCopy } from "../context";
import { COLOURS, UNSIZED, VALUES_ON, colourChange, colourNow, colourShown, coloured, counted } from "../tileLook";
import type { StringId } from "../strings";
import type { Order, Tile as TileData } from "../dashboards";
import HowMany from "../../charts/HowMany";

interface Props {
  tile: TileData;
  change: (id: string, look: Record<string, unknown>) => void;
  edits: {
    along: (id: string, count: number) => void;
    rest: (id: string, rest: "together" | "out") => void;
    order: (id: string, order: Order | "") => void;
  };
}

/** What is in one tile's chart, its colours and its numbers, set by hand. The engineer view has the rest, on the same widget. */
export default function TileLook({ tile, change, edits }: Props) {
  const { locale, t } = useCopy();
  const items = coloured(tile, locale);
  const count = counted(tile, locale);
  const values = !!tile.form && VALUES_ON.includes(tile.form) && tile.source !== "sql";
  const sized = !!tile.form && !UNSIZED.includes(tile.form) && tile.source !== "sql";
  return (
    <div className="sv-tile-look">
      {count?.along && (
        <HowMany
          label={t("tile.along")}
          labelClass="sv-tile-look-of"
          className="sv-btn sv-btn-row"
          value={count.chosenAlong}
          total={count.along}
          auto={t("tile.along_auto")}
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
        return (
          <label className="sv-tile-look-colour" key={`${item.whole ? "*" : ""}${item.of}`}>
            <span className="sv-swatch" style={{ background: colourShown(tile, items, item) }} aria-hidden />
            <span className="sv-tile-look-of">{item.whole ? t("look.whole") : item.label}</span>
            <select
              className="sv-btn sv-btn-row"
              aria-label={t("look.colour_of", { name: item.whole ? t("look.whole") : item.label })}
              value={now}
              onChange={(e) => change(tile.id, colourChange(tile, items, item, e.target.value))}
            >
              <option value="">{t("look.usual")}</option>
              {Object.keys(COLOURS).map((word) => (
                <option key={word} value={word}>
                  {t(`colour.${word}` as StringId)}
                </option>
              ))}
              {now && !COLOURS[now] && <option value={now}>{t("look.own", { colour: now })}</option>}
            </select>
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
          </select>
        </label>
      )}
    </div>
  );
}

import { useCopy } from "../context";
import { COLOURS, UNSIZED, VALUES_ON, colourChange, colourNow, coloured } from "../tileLook";
import type { StringId } from "../strings";
import type { Tile as TileData } from "../dashboards";

interface Props {
  tile: TileData;
  change: (id: string, look: Record<string, unknown>) => void;
}

/** Colours and numbers on one tile's chart, set by hand. The engineer view has the rest, on the same widget. */
export default function TileLook({ tile, change }: Props) {
  const { locale, t } = useCopy();
  const items = coloured(tile, locale);
  const values = !!tile.form && VALUES_ON.includes(tile.form);
  const sized = !!tile.form && !UNSIZED.includes(tile.form);
  if (!items.length && !values && !sized) return null;
  return (
    <div className="sv-tile-look">
      {items.map((item) => {
        const now = colourNow(tile.look, item);
        return (
          <label key={`${item.whole ? "*" : ""}${item.of}`}>
            <span className="sv-swatch" style={{ background: COLOURS[now] ?? (now || "transparent") }} aria-hidden />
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
          <span aria-hidden />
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

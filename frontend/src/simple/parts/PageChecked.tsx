import { useCopy } from "../context";
import type { Signed, Tile } from "../dashboards";
import { dateText } from "../format";

/** A figure that no check of havn's covers: one made in the engineer view, a metric without an answer, or an answer nobody has checked yet. */
export const uncheckedHere = (tile: Tile): boolean =>
  tile.form !== "text" && !tile.problem && !tile.image && (tile.trust ? !tile.trust.checks.length : tile.source !== "answer");

interface Props {
  tiles: Tile[];
  signed?: Signed | null;
  /** Given to whoever may change the dashboard. */
  sign?: (on: boolean) => void;
}

/** Said once for the page, and never under each number: whether anybody has checked what havn cannot check by itself. */
export default function PageChecked({ tiles, signed, sign }: Props) {
  const { locale, t } = useCopy();
  const open = tiles.filter(uncheckedHere).length;
  if (!open) return null;
  const all = open === tiles.filter((x) => x.form !== "text" && !x.image).length;
  const said = signed
    ? t(signed.holds ? "signed.by" : "signed.changed", { name: signed.name, date: dateText(locale, signed.at.slice(0, 10)) })
    : all
      ? t("signed.none")
      : t("signed.some", { count: open });
  return (
    <p className={`sv-front-checked sv-small sv-signed${signed?.holds ? "" : " sv-noprint"}`}>
      {said}
      {sign && (
        <button type="button" className="sv-textlink sv-noprint" title={signed?.holds ? undefined : t("signed.hint")} onClick={() => sign(!signed?.holds)}>
          {t(signed?.holds ? "signed.take_back" : signed ? "signed.again" : "signed.sign")}
        </button>
      )}
    </p>
  );
}

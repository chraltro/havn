import { useWentBack } from "../../useWentBack";
import { useCopy } from "../context";
import { moment } from "../format";

/** Said on every page for as long as it is news: somebody put a backup back, so the numbers are older. */
export default function WentBack() {
  const { locale, t } = useCopy();
  const [last, putAway] = useWentBack();
  if (!last?.at || !last.taken) return null;
  return (
    <div className="sv-as" role="status">
      <span>{t("back.said", { taken: moment(locale, last.taken), who: last.by || t("back.somebody"), at: moment(locale, last.at) })}</span>
      <button type="button" className="sv-textlink" onClick={putAway}>{t("back.ok")}</button>
    </div>
  );
}

import { useSignInOn } from "../../AuthContext";
import { simple } from "../api";
import { useCopy } from "../context";
import LoadState from "./LoadState";
import { useLoad } from "../pages/useLoad";
import { pageKey } from "../seen";
import Disclosure from "./Disclosure";

/** Where the data is, who sees it, what the language model gets and how it is deleted: enough to answer somebody who asks. */
export default function DataUse() {
  const { locale, t } = useCopy();
  const several = useSignInOn();
  const { data, failure, reload } = useLoad(() => simple.dataUse(), [], () => pageKey("data_use", locale));
  if (!data) return failure ? <LoadState failure={failure} retry={reload} /> : <p className="sv-small">{t("state.loading")}</p>;
  return (
    <div className="sv-datause">
      <h3>{t("datause.where")}</h3>
      <p>{t("datause.where_text")}</p>
      <h3>{t("datause.who")}</h3>
      {several ? (
        <>
          <p>{data.administrators ? t("datause.admins", { names: data.administrators }) : t("datause.admins_unnamed")}</p>
          <p>{t("datause.others")}</p>
          <p>{t("datause.opened")}</p>
        </>
      ) : (
        <p>{t("datause.only_you")}</p>
      )}
      <h3>{t("datause.model")}</h3>
      <p>{data.model && data.company ? t("datause.model_named", { model: data.model, company: data.company }) : t("datause.model_other")}</p>
      <p>{t(data.results ? "datause.sent" : "datause.sent_names")}</p>
      <h3>{t("datause.long")}</h3>
      <p>{t("datause.long_text")}</p>
    </div>
  );
}

/** The same, folded, where somebody is about to hand something over. */
export const DataUseFold = ({ file }: { file?: boolean }) => {
  const { t } = useCopy();
  return (
    <Disclosure label={t(file ? "datause.file" : "datause.title")}>
      <DataUse />
    </Disclosure>
  );
};

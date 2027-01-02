import { useCopy } from "../context";
import DataUse from "../parts/DataUse";
import PageTitle from "../parts/PageTitle";

export default function DataUsePage() {
  const { t } = useCopy();
  return (
    <div className="sv-page">
      <PageTitle behind name={t("datause.title")} />
      <DataUse />
    </div>
  );
}

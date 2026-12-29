import { useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import { ButtonLink } from "../parts/Button";
import DataUse from "../parts/DataUse";
import Heading from "../parts/Heading";

export default function DataUsePage() {
  const { t } = useCopy();
  return (
    <div className="sv-page">
      <Heading name={t("datause.title")} />
      <DataUse />
      <ActionBar>
        <ButtonLink kind="primary" href="/simple">
          {t("action.home")}
        </ButtonLink>
      </ActionBar>
    </div>
  );
}

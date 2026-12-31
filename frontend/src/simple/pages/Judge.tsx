import JudgePanel from "../../judge/JudgePanel";
import { useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import { ButtonLink } from "../parts/Button";
import Heading from "../parts/Heading";

/** The rows that wait for somebody to say something about them. */
export default function Judge({ model }: { model: string | null }) {
  const { locale, t } = useCopy();
  return (
    <div className="sv-page sv-judge">
      <Heading name={t("judge.title")} />
      <JudgePanel locale={locale} model={model} />
      <ActionBar>
        <ButtonLink href="/simple">{t("action.home")}</ButtonLink>
      </ActionBar>
    </div>
  );
}

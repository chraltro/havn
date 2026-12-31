import NotesPanel from "../../notes/NotesPanel";
import { useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import { ButtonLink } from "../parts/Button";
import Heading from "../parts/Heading";

/** What havn is to remember. `note` is the one the reader came for. */
export default function Notes({ note }: { note: string | null }) {
  const { locale, t } = useCopy();
  return (
    <div className="sv-page">
      <Heading name={t("notes.title")} />
      <NotesPanel locale={locale} first={note} />
      <ActionBar>
        <ButtonLink href="/simple/settings">{t("settings.title")}</ButtonLink>
      </ActionBar>
    </div>
  );
}

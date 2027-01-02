import NotesPanel from "../../notes/NotesPanel";
import { useCopy } from "../context";
import PageTitle from "../parts/PageTitle";

/** What havn is to remember. `note` is the one the reader came for. */
export default function Notes({ note }: { note: string | null }) {
  const { locale, t } = useCopy();
  return (
    <div className="sv-page">
      <PageTitle behind name={t("notes.title")} />
      <NotesPanel locale={locale} first={note} />
    </div>
  );
}

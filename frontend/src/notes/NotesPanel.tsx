import { useEffect, useId, useState } from "react";
import type { ButtonHTMLAttributes, FormEvent, TextareaHTMLAttributes } from "react";
import { simple } from "../simple/api";
import { dayText } from "../simple/format";
import { problem } from "../simple/problems";
import { tr, type StringId } from "../simple/strings";
import type { Locale, Note, NoteChange, Notes, Whose } from "../simple/types";
import "../looks/looks.css";
import "./notes.css";

type Say = (id: string, values?: Record<string, string | number>) => string;

/** Do something with the lists and show what they are afterwards. It says whether it could. */
type Run = (what: Promise<Notes>, back?: { whose: Whose; text: string }) => Promise<boolean>;

const Press = ({ main, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { main?: boolean }) => (
  <button type="button" className={main ? "hv-looks-btn hv-looks-main" : "hv-looks-btn"} {...rest} />
);

/** The words of a note. No more fit in one than the server keeps. */
type Field = Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "onChange"> & { change: (text: string) => void };
const Words = ({ change, ...rest }: Field) => (
  <textarea rows={2} maxLength={400} onChange={(e) => change(e.target.value)} {...rest} />
);

interface OfOne {
  note: Note;
  whose: Whose;
  notes: Notes;
  t: Say;
  locale: Locale;
  run: Run;
}

/** One note while it is being changed: its words, and what else can be done with it. */
function Open({ note, whose, notes, t, locale, run, close }: OfOne & { close: () => void }) {
  const [text, setText] = useState(note.text);
  const [busy, setBusy] = useState(false);
  const act = async (what: () => Promise<Notes>, back?: { whose: Whose; text: string }) => {
    setBusy(true);
    if (await run(what(), back)) close();
    else setBusy(false);
  };
  const change = (values: NoteChange) => () => simple.changeNote(whose, note.id, values, locale);
  const remove = () => act(() => simple.removeNote(whose, note.id, locale), { whose, text: note.text });
  const save = (e: FormEvent) => {
    e.preventDefault();
    if (text.trim() === note.text) close();
    else act(change({ text }));
  };
  return (
    <form className="hv-note-open" onSubmit={save}>
      <Words aria-label={t("notes.one")} autoFocus value={text} change={setText} />
      <span className="hv-looks-acts">
        <Press main type="submit" disabled={busy || !text.trim()}>
          {t("action.save")}
        </Press>
        <Press onClick={close}>
          {t("action.cancel")}
        </Press>
        <Press disabled={busy} onClick={() => act(change({ paused: !note.paused }))}>
          {t(note.paused ? "notes.resume" : "notes.pause")}
        </Press>
        {whose === "own" && !notes.alone && (
          <Press disabled={busy} onClick={() => act(change({ for_everyone: true }))}>
            {t(notes.can_write ? "notes.to_all" : "notes.suggest")}
          </Press>
        )}
        <Press disabled={busy} onClick={remove}>
          {t("notes.remove")}
        </Press>
      </span>
    </form>
  );
}

function Line({ may, first, ...p }: OfOne & { may: boolean; first: boolean }) {
  const { note, whose, notes, t, locale } = p;
  const [open, setOpen] = useState(first && may);
  if (open)
    return (
      <li>
        <Open {...p} close={() => setOpen(false)} />
      </li>
    );
  const who = whose !== "own" && !notes.alone && note.by;
  const from = [who, note.at && dayText(locale, note.at.slice(0, 10))].filter(Boolean).join(", ");
  return (
    <li>
      <span className={note.paused ? "hv-looks-name hv-note-paused" : "hv-looks-name"}>
        {note.text}
        {(from || note.paused) && (
          <span className="hv-looks-soft hv-looks-under">
            {note.paused && `${t("notes.paused")} `}
            {from}
          </span>
        )}
      </span>
      {whose === "suggested" ? (
        <span className="hv-looks-acts">
          {notes.can_write && (
            <Press main onClick={() => p.run(simple.changeNote(whose, note.id, { for_everyone: true }, locale))}>
              {t("notes.take_in")}
            </Press>
          )}
          <Press onClick={() => p.run(simple.removeNote(whose, note.id, locale))}>
            {t(notes.can_write ? "notes.refuse" : "notes.take_back")}
          </Press>
        </span>
      ) : (
        may && (
          <Press aria-label={t("notes.change_one", { text: note.text })} onClick={() => setOpen(true)}>
            {t("notes.change")}
          </Press>
        )
      )}
    </li>
  );
}

/** The field a new one is written in. */
function New({ whose, notes, t, locale, run }: Omit<OfOne, "note">) {
  const id = useId();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const everyone = whose === "everyone";
  const name = t(everyone && !notes.can_write ? "notes.new_suggested" : "notes.new");
  const add = async (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim() || busy) return;
    setBusy(true);
    if (await run(simple.addNote(everyone ? "everyone" : "own", text, locale))) {
      setText("");
      setOpen(false);
    }
    setBusy(false);
  };
  if (!open)
    return (
      <p>
        <Press onClick={() => setOpen(true)}>{name}</Press>
      </p>
    );
  return (
    <form className="hv-note-new" onSubmit={add}>
      <label className="hv-looks-soft" htmlFor={id}>
        {name}
      </label>
      <Words id={id} autoFocus placeholder={t(everyone ? "notes.like_all" : "notes.like_own")} value={text} change={setText} />
      <span className="hv-looks-acts">
        <Press main type="submit" disabled={busy || !text.trim()}>
          {t(everyone && !notes.can_write ? "notes.suggest_it" : "notes.add")}
        </Press>
        <Press onClick={() => setOpen(false)}>{t("action.cancel")}</Press>
      </span>
    </form>
  );
}

/**
 * What havn is to remember, in the settings of both views: notes for everybody, and one's own.
 * `first` is the note to open at once.
 */
export default function NotesPanel({ locale = "en", first }: { locale?: Locale; first?: string | null }) {
  const t: Say = (id, values) => tr(locale, id as StringId, values);
  const [notes, setNotes] = useState<Notes | null>(null);
  const [error, setError] = useState<string>();
  const [gone, setGone] = useState<{ whose: Whose; text: string } | null>(null);
  const run: Run = async (what, back) => {
    try {
      setNotes(await what);
      setError(undefined);
      setGone(back ?? null);
      return true;
    } catch (e) {
      setError(problem(locale, e));
      return false;
    }
  };
  useEffect(() => {
    run(simple.notes(locale));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [locale]);
  const said = error && (
    <p className="hv-looks-wrong" role="alert">
      {error}
    </p>
  );
  if (!notes) return said || null;
  const all = { notes, t, locale, run };
  const list = (whose: Whose, may: boolean) =>
    notes[whose].length > 0 && (
      <ul className="hv-looks-list">
        {notes[whose].map((note) => (
          <Line key={note.id} {...all} note={note} whose={whose} may={may} first={note.id === first} />
        ))}
      </ul>
    );
  return (
    <div className="hv-looks hv-notes">
      <p className="hv-looks-soft">{t(notes.alone ? "notes.help_alone" : "notes.help")}</p>
      {said}
      {gone && (
        <p className="hv-looks-soft" role="status">
          {t("notes.removed")}{" "}
          <Press onClick={() => run(simple.addNote(gone.whose === "own" ? "own" : "everyone", gone.text, locale))}>
            {t("notes.put_back")}
          </Press>
        </p>
      )}
      {notes.suggested.length > 0 && (
        <section>
          <h4>{t(notes.can_write ? "notes.suggested" : "notes.suggested_mine")}</h4>
          {list("suggested", false)}
        </section>
      )}
      <section>
        {!notes.alone && <h4>{t("notes.everyone")}</h4>}
        {list("everyone", notes.can_write)}
        <New {...all} whose="everyone" />
      </section>
      {(!notes.alone || notes.own.length > 0) && (
        <section>
          <h4>{t("notes.own")}</h4>
          {!notes.alone && <p className="hv-looks-soft">{t("notes.own_help")}</p>}
          {list("own", true)}
          {!notes.alone && <New {...all} whose="own" />}
        </section>
      )}
    </div>
  );
}

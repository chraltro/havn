import { useState, type ReactNode } from "react";
import { spanText } from "../../charts/format";
import { simple } from "../api";
import { useCopy } from "../context";
import { measured } from "../format";
import { YESTERDAY, type Home } from "../types";
import Button from "./Button";
import Morning from "./Morning";

interface Props {
  number: NonNullable<Home["first_number"]>;
  /** False for someone who may only read. */
  mayChange: boolean;
  /** Whether it can come by e-mail, or this person can set that up. */
  mail?: boolean;
  /** The number is an answer now, and stands among the others. */
  onFollowed: () => void;
}

/** One number before anybody has asked: havn chose it, so it can be kept or taken away. */
export default function FirstNumber({ number, mayChange, mail, onFollowed }: Props) {
  const { locale, t, why } = useCopy();
  const [gone, setGone] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string>();
  const [mailing, setMailing] = useState(false);
  const [note, setNote] = useState<ReactNode>(null);
  if (gone) return null;
  const follow = async () => {
    setError(undefined);
    setSaving(true);
    try {
      await simple.followFirstNumber(locale);
      onFollowed();
    } catch (e) {
      setError(why(e));
      setSaving(false);
    }
  };
  const takeAway = async () => {
    setError(undefined);
    try {
      await simple.takeAwayFirstNumber();
      setGone(true);
    } catch (e) {
      setError(why(e));
    }
  };
  return (
    <section className="sv-panel sv-first-number" aria-busy={saving}>
      <h2>{t(number.yesterday ? "first.yesterday" : number.from === "shop" ? "first.shop" : "first.books")}</h2>
      <p className="sv-figure">{measured(locale, Math.round(number.value), number.unit)}</p>
      <p className="sv-small">{t("first.when", { when: spanText(locale, number.start, number.end) })}</p>
      {number.than_usual && <p className="sv-cap">{number.than_usual}</p>}
      {number.left && <p className="sv-cap">{number.left}</p>}
      {mayChange && (
        <p className="sv-inline">
          <Button small disabled={saving} onClick={follow}>
            {t(saving ? "state.sending" : "first.keep")}
          </Button>
          <Button kind="quiet" small disabled={saving} onClick={takeAway}>
            {t("first.away")}
          </Button>
        </p>
      )}
      {mail && number.from === "shop" && !note && (
        <p>
          <button type="button" className="sv-textlink sv-small" onClick={() => setMailing(true)}>
            {t("morning.short")}
          </button>
        </p>
      )}
      {note && <p role="status">{note}</p>}
      {mailing && (
        <Morning
          slug={YESTERDAY}
          close={(said) => {
            setMailing(false);
            setNote(said ?? null);
          }}
        />
      )}
      {error && (
        <p className="sv-field-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

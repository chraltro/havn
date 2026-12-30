import { useState } from "react";
import { simple } from "../../simple/api";
import { useCopy } from "../../simple/context";
import Button from "../../simple/parts/Button";
import Field from "../../simple/parts/Field";
import ReadsHidden from "../../simple/parts/ReadsHidden";
import type { May } from "../../simple/types";

const MAY: May[] = ["see", "ask", "connect"];

/** Change what somebody else may do, or take the login away. A link until it is pressed, so the list stays a list. */
export default function ChangeMay({ username, name, may, code, onDone }: { username: string; name: string; may: May; code: boolean; onDone: () => void }) {
  const { t, why } = useCopy();
  const [open, setOpen] = useState(false);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string>();
  const [error, setError] = useState<string>();

  const change = async (to: May) => {
    setBusy(true);
    setError(undefined);
    try {
      await simple.changeMay(username, to);
      setSaid(t("settings.may_changed", { name }));
      setOpen(false);
      onDone();
    } catch (e) {
      setError(why(e));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await simple.removePerson(username);
      onDone();
    } catch (e) {
      setError(why(e));
      setAsking(false);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {open ? (
        <>
          <Field
            field={{ name: `may_${username}`, label: t("settings.may_of", { name }), type: "select", required: true, options: MAY.map((m) => ({ id: m, label: t(`settings.may_${m}`) })) }}
            value={may}
            onChange={(v) => change(v as May)}
            error={error}
            disabled={busy}
          />
          {code && <ReadsHidden may="ask" code />}
          <ReadsHidden may="connect" code={code} />
          {asking ? (
            <div role="group" aria-label={t("settings.remove", { name })}>
              <p>{t("settings.remove_ask", { name })}</p>
              <div className="sv-inline">
                <Button kind="danger" small disabled={busy} onClick={remove}>{t("settings.remove_do")}</Button>
                <Button kind="quiet" small disabled={busy} onClick={() => setAsking(false)}>{t("action.cancel")}</Button>
              </div>
            </div>
          ) : (
            <button type="button" className="sv-textlink sv-small" style={{ justifySelf: "start" }} onClick={() => setAsking(true)}>
              {t("settings.remove", { name })}
            </button>
          )}
        </>
      ) : (
        <button type="button" className="sv-textlink sv-small" style={{ justifySelf: "start" }} aria-label={t("settings.may_of", { name })} onClick={() => setOpen(true)}>
          {t("settings.may_change")}
        </button>
      )}
      {said && !open && <span role="status" className="sv-small">{said}</span>}
    </>
  );
}

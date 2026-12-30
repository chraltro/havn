import { useEffect, useState } from "react";
import { api } from "../../api";
import { useCopy } from "../../simple/context";
import Button from "../../simple/parts/Button";
import Field from "../../simple/parts/Field";
import Heading from "../../simple/parts/Heading";
import Notice from "../../simple/parts/Notice";
import Waiting from "../../Waiting";

/** The server's MIN_PASSWORD_LENGTH. */
const LEAST = 8;

/** Opened from a link an administrator made: a new password, once, without the old one. */
export default function NewPassword() {
  const { t, why } = useCopy();
  const [key] = useState(() => window.location.hash.slice(1));
  const [who, setWho] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  const [failure, setFailure] = useState<unknown>(null);
  useEffect(() => {
    api.newPassword(key || "-").then((r) => setWho(r.username), setFailure);
  }, [key]);
  const save = async () => {
    if (password.length < LEAST) return setProblem(t("password.least"));
    setBusy(true);
    setProblem(undefined);
    try {
      const { token } = await api.newPassword(key, password);
      api.setToken(token!);
      window.location.replace("/simple");
    } catch (e) {
      setProblem(why(e));
      setBusy(false);
    }
  };
  if (failure) return <Notice title={t("password.title")}>{why(failure)}</Notice>;
  return (
    <div className="sv-page">
      <Heading name={t("password.title")} />
      {!who ? (
        <Waiting label={t("state.loading")} lines={4} />
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          <p className="sv-lead">{t("password.for", { name: who })}</p>
          {/* For the browser's own list of passwords. */}
          <input type="text" name="username" autoComplete="username" value={who} readOnly hidden />
          <Field
            field={{ name: "new", label: t("settings.password_new"), help: t("password.least"), type: "secret", required: true, autocomplete: "new-password" }}
            value={password}
            onChange={setPassword}
            error={problem}
            disabled={busy}
            autoFocus
            maxLength={500}
          />
          <Button kind="primary" type="submit" disabled={busy}>
            {t("password.use")}
          </Button>
        </form>
      )}
    </div>
  );
}

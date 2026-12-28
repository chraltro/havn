import { useRef, useState } from "react";
import { useAuth } from "../../AuthContext";
import { copyText } from "../../clipboard";
import { simple, StatusError } from "../api";
import { useCopy } from "../context";
import { period, whole } from "../format";
import { chooseLanguage, LANGUAGES } from "../language";
import { chooseLook, useLook, type Look } from "../look";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Field from "../parts/Field";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import { navigate } from "../route";
import type { Locale, May, Settings as Data } from "../types";
import { pageKey } from "../seen";
import { useLoad } from "./useLoad";

const MAY: May[] = ["see", "ask", "connect"];

export default function Settings() {
  const { locale, t } = useCopy();
  const look = useLook();
  const { data, failure, reload } = useLoad<Data>(() => simple.settings(), [], () => pageKey("settings", locale));
  const { authEnabled, currentUser, handleLogout } = useAuth();
  const signOut = () => {
    navigate("/simple", { replace: true });
    handleLogout();
  };
  return (
    <div className="sv-page">
      <Heading name={t("settings.title")} />
      <Field
        field={{ name: "language", label: t("settings.language"), help: t("settings.language_help"), type: "select", required: true, options: LANGUAGES }}
        value={locale}
        onChange={(v) => chooseLanguage(v as Locale)}
      />
      <Field
        field={{
          name: "look",
          label: t("settings.look"),
          type: "select",
          required: true,
          options: [
            { id: "light", label: t("look.light") },
            { id: "dark", label: t("look.dark") },
          ],
        }}
        value={look}
        onChange={(v) => chooseLook(v as Look)}
      />
      {data?.logins && <OwnPassword />}
      {!data ? (
        <LoadState failure={failure} retry={reload} />
      ) : (
        data.can_manage && (
          <>
            <People data={data} onChange={reload} />
            <Model data={data} />
          </>
        )
      )}
      <ActionBar>
        <ButtonLink kind="primary" href="/simple">
          {t("action.home")}
        </ButtonLink>
        {authEnabled && currentUser && <Button onClick={signOut}>{t("settings.sign_out", { name: currentUser.display_name || currentUser.username })}</Button>}
      </ActionBar>
    </div>
  );
}

function OwnPassword() {
  const { locale, t, why } = useCopy();
  const empty = { current: "", new: "" };
  const [passwords, setPasswords] = useState(empty);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});

  const save = async () => {
    setBusy(true);
    setErrors({});
    setSaved(false);
    try {
      await simple.changePassword(passwords, locale);
      setPasswords(empty);
      setSaved(true);
    } catch (e) {
      const fields = e instanceof StatusError ? e.body?.field_errors : undefined;
      setErrors(fields ?? { form: why(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      className="sv-section"
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      <h2>{t("settings.own_password")}</h2>
      {(["current", "new"] as const).map((name) => (
        <Field
          key={name}
          field={{ name, label: t(name === "new" ? "settings.password_new" : "settings.password_now"), type: "secret", required: true, autocomplete: `${name}-password` }}
          value={passwords[name]}
          onChange={(v) => setPasswords({ ...passwords, [name]: v })}
          error={errors[name]}
          disabled={busy}
          maxLength={500}
        />
      ))}
      <Button type="submit" disabled={busy || !passwords.current || !passwords.new}>
        {t("settings.password_save")}
      </Button>
      {errors.form && (
        <p className="sv-field-error" role="alert">
          {errors.form}
        </p>
      )}
      {saved && <p role="status">{t("settings.password_saved")}</p>}
    </form>
  );
}

function People({ data, onChange }: { data: Data; onChange: () => void }) {
  const { t } = useCopy();
  return (
    <section className="sv-section">
      <h2>{t("settings.people")}</h2>
      {data.logins ? (
        <>
          <ul className="sv-rows sv-people">
            {(data.people ?? []).map((p) => (
              <li key={p.username}>
                <span className="sv-col">{p.name || p.username}</span>
                <span className="sv-small">
                  {[p.name && p.name !== p.username && p.username, t(`settings.can_${p.may}`), p.simple_only && t("settings.simple_only")]
                    .filter(Boolean)
                    .join(". ")}
                </span>
              </li>
            ))}
          </ul>
          <Invite onDone={onChange} />
        </>
      ) : (
        <p>{t("settings.no_logins")}</p>
      )}
    </section>
  );
}

function Invite({ onDone }: { onDone: () => void }) {
  const { locale, t, why } = useCopy();
  const empty = { name: "", username: "", may: "ask" as May, simple_only: true };
  const [person, setPerson] = useState(empty);
  const [made, setMade] = useState<{ username: string; password: string } | null>(null);
  const [copied, setCopied] = useState<"done" | "refused" | null>(null);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const field = useRef<HTMLInputElement>(null);

  const create = async () => {
    setBusy(true);
    setErrors({});
    try {
      setMade(await simple.invite(person, locale));
      setCopied(null);
      setPerson(empty);
      onDone();
    } catch (e) {
      const fields = e instanceof StatusError ? e.body?.field_errors : undefined;
      setErrors(fields ?? { form: why(e) });
    } finally {
      setBusy(false);
    }
  };
  const copy = async () => {
    setCopied((await copyText(made!.password, field.current)) ? "done" : "refused");
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        create();
      }}
    >
      <h3 className="sv-links-title">{t("settings.invite")}</h3>
      <Field
        field={{ name: "name", label: t("settings.name"), required: false }}
        value={person.name}
        onChange={(name) => setPerson({ ...person, name })}
        disabled={busy}
        maxLength={200}
      />
      <Field
        field={{ name: "username", label: t("settings.username"), help: t("settings.username_help"), required: true }}
        value={person.username}
        onChange={(username) => setPerson({ ...person, username })}
        error={errors.username}
        disabled={busy}
        maxLength={100}
      />
      <Field
        field={{
          name: "may",
          label: t("settings.may"),
          type: "select",
          required: true,
          options: MAY.map((m) => ({ id: m, label: t(`settings.may_${m}`) })),
        }}
        value={person.may}
        onChange={(may) => setPerson({ ...person, may: may as May })}
        disabled={busy}
      />
      <label className="sv-option">
        <input
          type="checkbox"
          checked={person.simple_only}
          disabled={busy}
          onChange={() => setPerson({ ...person, simple_only: !person.simple_only })}
        />
        <span className="sv-option-name">{t("settings.simple_only")}</span>
        <span className="sv-option-text">{t("settings.simple_only_help")}</span>
      </label>
      <Button type="submit" disabled={busy || !person.username.trim()}>
        {t("settings.create")}
      </Button>
      {errors.form && (
        <p className="sv-field-error" role="alert">
          {errors.form}
        </p>
      )}
      {made && (
        <div className="sv-made">
          <p role="status">{t("settings.made", { username: made.username })}</p>
          <div className="sv-inline">
            <div className="sv-field">
              <label htmlFor="sv-password">{t("settings.password")}</label>
              <input id="sv-password" ref={field} readOnly value={made.password} autoComplete="off" onFocus={(e) => e.target.select()} />
            </div>
            <Button onClick={copy}>{t(copied === "done" ? "settings.copied" : copied === "refused" ? "settings.copy_refused" : "settings.copy")}</Button>
          </div>
        </div>
      )}
    </form>
  );
}

function Model({ data }: { data: Data }) {
  const { locale, t } = useCopy();
  const { model, usage } = data;
  if (!model || !usage) return null;
  const tokens = whole(locale, usage.tokens);
  const month = period(locale, `${usage.month}-01`, "month");
  return (
    <section className="sv-section">
      <h2>{t("settings.model")}</h2>
      <p>{t(model.ready ? "settings.model_ready" : "settings.model_missing", { name: model.name })}</p>
      <p>
        {usage.cap
          ? t("settings.used_of", { tokens, month, cap: whole(locale, usage.cap), percent: whole(locale, Math.round((usage.tokens / usage.cap) * 100)) })
          : t("settings.used", { tokens, month })}{" "}
        {t("settings.token_help")}
      </p>
      {usage.cap_reached && <p>{t("settings.capped")}</p>}
    </section>
  );
}

import { useId, useRef, useState } from "react";
import { useAuth } from "../../AuthContext";
import { copyText } from "../../clipboard";
import { simple, StatusError } from "../api";
import { useCopy } from "../context";
import { period, whole } from "../format";
import { chooseLanguage, LANGUAGES } from "../language";
import { chooseLook, useHighContrast, useLookChoice, type LookChoice } from "../look";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import { read, unfit } from "../parts/AddOwn";
import Field from "../parts/Field";
import Disclosure from "../parts/Disclosure";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import LooksPanel from "../../looks/LooksPanel";
import { forgetLogo, LogoPicture } from "../parts/Logo";
import { MorningList } from "../parts/Morning";
import { chooseTextSize, TEXT_SIZES, useTextSize, type TextSize } from "../textSize";
import type { Locale, May, Settings as Data } from "../types";
import { pageKey } from "../seen";
import ReadsHidden, { readsHidden } from "../parts/ReadsHidden";
import ChangeMay from "./ChangeMay";
import { useLoad } from "./useLoad";

const MAY: May[] = ["see", "ask", "connect"];

export default function Settings() {
  const { locale, t } = useCopy();
  const look = useLookChoice();
  const contrast = useHighContrast();
  const text = useTextSize();
  const { data, failure, reload } = useLoad<Data>(() => simple.settings(), [], () => pageKey("settings", locale));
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
          help: contrast ? t("look.contrast") : undefined,
          options: [
            { id: "device", label: t("look.device") },
            { id: "light", label: t("look.light") },
            { id: "dark", label: t("look.dark") },
          ],
        }}
        value={look}
        onChange={(v) => chooseLook(v as LookChoice)}
      />
      <Field
        field={{ name: "text", label: t("settings.text"), type: "select", required: true, options: TEXT_SIZES.map((id) => ({ id, label: t(`text.${id}`) })) }}
        value={text}
        onChange={(v) => chooseTextSize(v as TextSize)}
      />
      <MorningList manages={data?.can_manage} />
      {data?.logins && <OwnPassword />}
      <p className="sv-section">
        <Link className="sv-textlink" href="/simple/rules">
          {t("rules.title")}
        </Link>
        <span className="sv-small sv-below">{t("rules.what")}</span>
      </p>
      <p className="sv-section">
        <Link className="sv-textlink" href="/simple/data">
          {t("datause.title")}
        </Link>
      </p>
      {!data ? (
        <LoadState failure={failure} retry={reload} />
      ) : (
        data.can_manage && (
          <>
            <People data={data} onChange={reload} />
            <OwnLogo />
            <OwnLook />
            <Model data={data} />
            <p className="sv-section">
              <Link className="sv-textlink" href="/simple/links">
                {t("links.title")}
              </Link>
            </p>
          </>
        )
      )}
      <ActionBar>
        <ButtonLink href="/simple">
          {t("action.home")}
        </ButtonLink>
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
    setSaved(false);
    const missing = (["current", "new"] as const).filter((name) => !passwords[name]);
    setErrors(Object.fromEntries(missing.map((name) => [name, t(name === "new" ? "settings.need_new" : "settings.need_now")])));
    if (missing.length) return;
    setBusy(true);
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
          field={{ name, label: t(name === "new" ? "settings.password_new" : "settings.password_now"), type: "secret", help: name === "new" ? t("settings.password_help") : undefined, required: true, autocomplete: `${name}-password` }}
          value={passwords[name]}
          onChange={(v) => setPasswords({ ...passwords, [name]: v })}
          error={errors[name]}
          disabled={busy}
          maxLength={500}
        />
      ))}
      <Button type="submit" disabled={busy}>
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
  const { currentUser } = useAuth();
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
                  {[p.name && p.name !== p.username && p.username, t(`settings.can_${p.may}`), p.simple_only && t("settings.simple_only"), readsHidden(p.may, !!p.code) && t("settings.reads_hidden"), p.limited && t("settings.limited")]
                    .filter(Boolean)
                    .join(". ")}
                </span>
                {p.username !== currentUser?.username && <ChangeMay username={p.username} name={p.name || p.username} may={p.may} code={!!p.code} onDone={onChange} />}
                {p.may !== "connect" && (
                  <Link className="sv-textlink sv-small" href={`/simple/people/${encodeURIComponent(p.username)}`} aria-label={t("sees.title", { name: p.name || p.username })}>
                    {t("sees.link")}
                  </Link>
                )}
                <NewPasswordLink username={p.username} name={p.name || p.username} />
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

/** For somebody who has forgotten theirs: a link to send them. */
function NewPasswordLink({ username, name }: { username: string; name: string }) {
  const { t, why } = useCopy();
  const [link, setLink] = useState<{ url: string; hours: number } | null>(null);
  const [error, setError] = useState<string>();
  const make = async () => {
    setError(undefined);
    try {
      const { path, hours } = await simple.passwordLink(username);
      setLink({ url: window.location.origin + path, hours });
    } catch (e) {
      setError(why(e));
    }
  };
  if (link) return <CopyRow label={t("settings.link")} value={link.url} said={t("settings.forgot_link", { name, hours: link.hours })} />;
  return (
    <>
      <button type="button" className="sv-textlink sv-small" aria-label={`${t("settings.forgot")}: ${name}`} onClick={make}>
        {t("settings.forgot")}
      </button>
      {error && (
        <p className="sv-field-error" role="alert">
          {error}
        </p>
      )}
    </>
  );
}

/** Something made once, to be copied and sent. */
function CopyRow({ label, value, said }: { label: string; value: string; said: string }) {
  const { t } = useCopy();
  const id = useId();
  const field = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState<"done" | "refused" | null>(null);
  const copy = async () => setCopied((await copyText(value, field.current)) ? "done" : "refused");
  return (
    <div className="sv-made">
      <p role="status">{said}</p>
      <div className="sv-inline">
        <div className="sv-field">
          <label htmlFor={id}>{label}</label>
          <input id={id} ref={field} readOnly value={value} autoComplete="off" onFocus={(e) => e.target.select()} />
        </div>
        <Button onClick={copy}>{t(copied === "done" ? "settings.copied" : copied === "refused" ? "settings.copy_refused" : "settings.copy")}</Button>
      </div>
    </div>
  );
}

function Invite({ onDone }: { onDone: () => void }) {
  const { locale, t, why } = useCopy();
  const empty = { name: "", username: "", may: "ask" as May, simple_only: true };
  const [person, setPerson] = useState(empty);
  const [made, setMade] = useState<{ username: string; password: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});

  const create = async () => {
    if (!person.username.trim()) return setErrors({ username: t("settings.need_username") });
    setBusy(true);
    setErrors({});
    try {
      setMade(await simple.invite(person, locale));
      setPerson(empty);
      onDone();
    } catch (e) {
      const fields = e instanceof StatusError ? e.body?.field_errors : undefined;
      setErrors(fields ?? { form: why(e) });
    } finally {
      setBusy(false);
    }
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
      <ReadsHidden may={person.may} code={!person.simple_only} />
      <Button type="submit" disabled={busy}>
        {t("settings.create")}
      </Button>
      {errors.form && (
        <p className="sv-field-error" role="alert">
          {errors.form}
        </p>
      )}
      {made && <CopyRow key={made.password} label={t("settings.password")} value={made.password} said={t("settings.made", { username: made.username })} />}
    </form>
  );
}

/** The company's colours, font and way of writing amounts, beside its logo. */
export function OwnLook() {
  const { locale, t } = useCopy();
  return (
    <section className="sv-section">
      <h2>{t("looks.title")}</h2>
      <LooksPanel locale={locale} />
    </section>
  );
}

/** The company's logo. It is on dashboards, reports and what is shared, and nowhere before there is one. */
export function OwnLogo() {
  const { locale, t, why } = useCopy();
  const { data, reload } = useLoad(() => simple.logo(), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const file = useRef<HTMLInputElement>(null);
  const keep = async (chosen: File | null) => {
    const wrong = chosen && unfit(chosen);
    setError(wrong ? t(wrong) : undefined);
    if (wrong) return;
    setBusy(true);
    try {
      await simple.saveLogo(chosen && (await read(chosen)), locale);
      forgetLogo();
      reload();
    } catch (e) {
      setError(why(e));
    } finally {
      setBusy(false);
    }
  };
  if (!data) return null;
  return (
    <section className="sv-section">
      <h2>{t("settings.logo")}</h2>
      <LogoPicture src={data.logo} />
      <p className="sv-small">{t("settings.logo_help")}</p>
      <span className="sv-actions">
        <Button disabled={busy} onClick={() => file.current?.click()}>
          {t(data.logo ? "settings.logo_other" : "settings.logo_choose")}
        </Button>
        {data.logo && (
          <Button kind="quiet" disabled={busy} onClick={() => keep(null)}>
            {t("settings.logo_remove")}
          </Button>
        )}
      </span>
      <input
        ref={file}
        type="file"
        accept="image/png,image/jpeg"
        hidden
        aria-label={t("settings.logo")}
        onChange={(e) => {
          const chosen = e.target.files?.[0];
          if (chosen) void keep(chosen);
          e.target.value = "";
        }}
      />
      {error && (
        <p className="sv-field-error" role="alert">
          {error}
        </p>
      )}
    </section>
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
      <p>{t(model.ready ? "settings.model_ready" : "settings.model_missing", { name: model.ready && model.name.startsWith("Claude") ? t("settings.claude") : model.name })}</p>
      <p>
        {usage.questions !== undefined && t("settings.questions", { count: usage.questions, month })} {t(model.own_sign_in ? "settings.no_bill" : "settings.bill")}
      </p>
      <Disclosure label={t("settings.tokens")}>
      <p>
        {usage.cap
          ? t("settings.used_of", { tokens, month, cap: whole(locale, usage.cap), percent: whole(locale, Math.round((usage.tokens / usage.cap) * 100)) })
          : t("settings.used", { tokens, month })}{" "}
        {t("settings.token_help")}
      </p>
      </Disclosure>
      {usage.cap_reached && <p>{t("settings.capped")}</p>}
    </section>
  );
}

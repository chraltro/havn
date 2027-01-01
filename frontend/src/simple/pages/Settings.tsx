import { useRef, useState } from "react";
import { simple } from "../api";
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
import type { StringId } from "../strings";
import { chooseTextSize, TEXT_SIZES, useTextSize, type TextSize } from "../textSize";
import type { ModelChoice } from "../../api/types/files";
import type { Locale, Settings as Data } from "../types";
import { pageKey } from "../seen";
import { useLoad } from "./useLoad";
import { brought } from "../brought";

export default function Settings() {
  const { OwnPassword, People, DeleteWorkspace } = brought();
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
      {OwnPassword && data?.logins && <OwnPassword />}
      <p className="sv-section">
        <Link className="sv-textlink" href="/simple/rules">
          {t("rules.title")}
        </Link>
        <span className="sv-small sv-below">{t("rules.what")}</span>
      </p>
      <p className="sv-section">
        <Link className="sv-textlink" href="/simple/notes">
          {t("notes.title")}
        </Link>
        <span className="sv-small sv-below">{t("notes.what")}</span>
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
            {People && <People data={data} onChange={reload} />}
            <OwnLogo />
            <OwnLook />
            <Model data={data} />
            {brought().pages?.links && (
              <p className="sv-section">
                <Link className="sv-textlink" href="/simple/links">
                  {t("links.title")}
                </Link>
              </p>
            )}
            {DeleteWorkspace && <DeleteWorkspace />}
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

/** Which model works out answers, and how much it thinks. Another service's models are named in project.yml. */
function WhichModel() {
  const { t, why } = useCopy();
  const { data } = useLoad(() => simple.modelChoice(), []);
  const [kept, setKept] = useState<ModelChoice>();
  const [error, setError] = useState<string>();
  const now = kept ?? data;
  if (!now?.models.length) return null;
  const choose = async (model: string, effort: string) => {
    setError(undefined);
    setKept({ ...now, model, effort });
    try {
      setKept(await simple.saveModelChoice(model, effort));
    } catch (e) {
      setKept(now);
      setError(why(e));
    }
  };
  return (
    <>
      <Field
        field={{ name: "model", label: t("settings.which"), type: "select", required: true, options: now.models.map((m) => ({ id: m.id, label: m.name })) }}
        value={now.model}
        onChange={(v) => void choose(v, now.effort)}
      />
      <Field
        field={{
          name: "effort",
          label: t("settings.effort"),
          help: t("settings.effort_help"),
          type: "select",
          required: true,
          options: now.efforts.map((id) => ({ id, label: t(`effort.${id}` as StringId) })),
        }}
        value={now.effort}
        error={error}
        onChange={(v) => void choose(now.model, v)}
      />
    </>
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
      <WhichModel />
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

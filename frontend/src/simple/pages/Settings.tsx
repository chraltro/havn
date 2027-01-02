import { useRef, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { period, whole } from "../format";
import { chooseLanguage, LANGUAGES } from "../language";
import { chooseLook, useHighContrast, useLookChoice, type LookChoice } from "../look";
import Button from "../parts/Button";
import { read, unfit } from "../parts/AddOwn";
import Field from "../parts/Field";
import Disclosure from "../parts/Disclosure";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import PageTitle from "../parts/PageTitle";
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
      <PageTitle name={t("settings.title")} />
      <section className="sv-set">
      <h2>{t("settings.for_you")}</h2>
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
      {OwnPassword && data?.logins && (
        <Disclosure label={t("settings.row_password")}>
          <OwnPassword />
        </Disclosure>
      )}
      </section>
      <section className="sv-set">
        <h2>{t("settings.for_all")}</h2>
        <To href="/simple/rules" name={t("rules.title")} says={t("rules.what")} />
        <To href="/simple/notes" name={t("notes.title")} says={t("notes.what")} />
        {People && data?.can_manage && (
          <Disclosure label={<Named name={t("settings.row_people")} says={t("settings.row_people_what")} />}>
            <People data={data} onChange={reload} />
          </Disclosure>
        )}
        {data?.can_manage && (
          <Disclosure label={t("settings.row_looks")}>
            <OwnLogo />
            <OwnLook />
          </Disclosure>
        )}
      </section>
      <section className="sv-set">
        <h2>{t("settings.for_data")}</h2>
        <To href="/simple/data" name={t("datause.title")} />
        {data?.can_manage && brought().pages?.links && <To href="/simple/links" name={t("links.title")} />}
        {data?.can_manage && <Model data={data} />}
      </section>
      {!data ? <LoadState failure={failure} retry={reload} /> : data.can_manage && DeleteWorkspace && <DeleteWorkspace />}
    </div>
  );
}

const Named = ({ name, says }: { name: string; says?: string }) => (
  <>
    {name}
    {says && <span className="sv-small sv-below">{says}</span>}
  </>
);

/** A line that goes to a page of its own. */
const To = ({ href, name, says }: { href: string; name: string; says?: string }) => (
  <Link className="sv-set-to" href={href}>
    <span>
      <Named name={name} says={says} />
    </span>
  </Link>
);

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
    <Disclosure label={t("settings.model")} open={!model.ready || !!usage.cap_reached}>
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
    </Disclosure>
  );
}

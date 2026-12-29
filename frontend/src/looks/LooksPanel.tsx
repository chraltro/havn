import { useMemo, useRef, useState } from "react";
import Chart from "../charts/Chart";
import { BrandContext } from "../charts/brand";
import { problem } from "../simple/problems";
import { simple } from "../simple/api";
import { tr, type StringId } from "../simple/strings";
import { FONT_NAMES, themed } from "../simple/themes";
import type { Locale } from "../simple/types";
import ColorField, { ColorRow } from "./ColorField";
import { keepLooks, useLooks, type Looks, type SavedLook } from "./CompanyBrand";

type Draft = Omit<SavedLook, "id"> & { id?: string };
export const AMOUNTS = ["whole", "ore", "thousand", "million"] as const;

/** The colours of a look as small squares beside its name. */
export const Dots = ({ colors = [] }: { colors?: string[] }) => (
  <span className="hv-looks-dots" aria-hidden>
    {colors.map((c) => (
      <span key={c} style={{ background: c }} />
    ))}
  </span>
);

/** What a chart and its words look like with `look`, before it is saved. */
function Try({ look, locale }: { look: Draft; locale: Locale }) {
  const colors = look.colors ?? [];
  const names = ["A", "B", "C", "D"].slice(0, Math.max(1, Math.min(4, colors.length)));
  const brand = useMemo(() => ({ ...look, palette: colors }), [look]); // eslint-disable-line react-hooks/exhaustive-deps
  const rows = useMemo(() => [30, 42, 36, 51].map((v, i) => [`${i + 1}`, ...names.map((_, n) => v + ((n * 17 + i * 9) % 23))]), [names.length]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="hv-looks-try hv-looks-whole" style={themed({ base: brand })} aria-label={tr(locale, "looks.preview")} role="group">
      <div className="hv-looks-try-tile">
        <strong>{tr(locale, "looks.sample_title")}</strong>
        <p className="hv-looks-soft">{tr(locale, "looks.sample_text")}</p>
        <BrandContext.Provider value={brand}>
          <Chart type="grouped" columns={["", ...names]} rows={rows} height={150} locale={locale} name={tr(locale, "looks.preview")} />
        </BrandContext.Provider>
      </div>
    </div>
  );
}

interface FormProps {
  start: Draft;
  leftOut?: string[];
  locale: Locale;
  /** Whether this person may say what the whole company uses. */
  company: boolean;
  first: boolean;
  done: (looks?: Looks & { id?: string }) => void;
}

function LookForm({ start, leftOut = [], locale, company, first, done }: FormProps) {
  const t = (id: string, values?: Record<string, string | number>) => tr(locale, id as StringId, values);
  const [look, setLook] = useState<Draft>(start);
  const [everybody, setEverybody] = useState(company && first);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const set = (change: Partial<Draft>) => setLook({ ...look, ...change });
  const save = async () => {
    setBusy(true);
    setError(undefined);
    try {
      const { id, palette: _, ...kept } = look;
      done(await simple.saveLook({ look: kept, id: id ?? null, company: everybody }, locale));
    } catch (e) {
      setError(problem(locale, e));
      setBusy(false);
    }
  };
  /** A colour that may be left to havn. */
  const optional = (key: "background" | "text" | "accent") => (
    <>
      <span className="hv-looks-label">{t(`looks.${key}`)}</span>
      <span className="hv-looks-pair">
        <ColorField settled locale={locale} colors={look.colors} unset={!look[key]} value={look[key] ?? (key === "background" ? "#ffffff" : key === "accent" ? (look.colors?.[0] ?? "#17907a") : "#000000")} aria-label={t(`looks.${key}`)} onChange={(hex) => set({ [key]: hex })} />
        {look[key] ? (
          <button type="button" className="hv-looks-btn" onClick={() => set({ [key]: undefined })}>
            {t("looks.none")}
          </button>
        ) : (
          <span className="hv-looks-soft">{t(`looks.${key}_usual`)}</span>
        )}
      </span>
    </>
  );
  return (
    <form
      className="hv-looks-form"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      {leftOut.length > 0 && (
        <p className="hv-looks-whole hv-looks-soft" role="status">
          {t("looks.left_out", { names: leftOut.join(", ") })}
        </p>
      )}
      <label htmlFor="hv-look-name">{t("looks.name")}</label>
      <input id="hv-look-name" type="text" maxLength={60} autoFocus value={look.name} onChange={(e) => set({ name: e.target.value })} />
      <span className="hv-looks-label">{t("looks.colours")}</span>
      <ColorRow label={t("looks.colours")} locale={locale} colors={look.colors ?? []} onChange={(colors) => set({ colors })} />
      {optional("background")}
      {optional("text")}
      {optional("accent")}
      <label htmlFor="hv-look-font">{t("looks.font")}</label>
      <span>
        <input id="hv-look-font" type="text" maxLength={60} value={look.font ?? ""} placeholder="Brandon Grotesque" onChange={(e) => set({ font: e.target.value || undefined })} />
        <span className="hv-looks-soft hv-looks-under">{t("looks.font_help")}</span>
      </span>
      <label htmlFor="hv-look-fallback">{t("looks.fallback")}</label>
      <select id="hv-look-fallback" value={look.fallback ?? ""} onChange={(e) => set({ fallback: e.target.value || undefined })}>
        <option value="">{t("theme.font_usual")}</option>
        {FONT_NAMES.map((f) => (
          <option key={f} value={f}>
            {t(`font.${f}`)}
          </option>
        ))}
      </select>
      <label htmlFor="hv-look-amounts">{t("look.amounts")}</label>
      <select id="hv-look-amounts" value={look.amounts ?? ""} onChange={(e) => set({ amounts: (e.target.value || undefined) as Draft["amounts"] })}>
        <option value="">{t("look.amounts_whole")}</option>
        {AMOUNTS.slice(1).map((a) => (
          <option key={a} value={a}>
            {t(`look.amounts_${a}`)}
          </option>
        ))}
      </select>
      <Try look={look} locale={locale} />
      {company && (
        <label className="hv-looks-whole">
          <input type="checkbox" checked={everybody} onChange={(e) => setEverybody(e.target.checked)} /> {t("looks.everybody")}
        </label>
      )}
      {error && (
        <p className="hv-looks-whole hv-looks-wrong" role="alert">
          {error}
        </p>
      )}
      <span className="hv-looks-acts hv-looks-whole">
        <button type="submit" className="hv-looks-btn hv-looks-main" disabled={busy || !look.name.trim()}>
          {t("action.save")}
        </button>
        <button type="button" className="hv-looks-btn" onClick={() => done()}>
          {t("action.cancel")}
        </button>
      </span>
    </form>
  );
}

/** The company's look and the others that are saved, in the settings of both views. */
export default function LooksPanel({ locale = "en" }: { locale?: Locale }) {
  const t = (id: string, values?: Record<string, string | number>) => tr(locale, id as StringId, values);
  const now = useLooks();
  const file = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState<{ look: Draft; leftOut?: string[] } | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [error, setError] = useState<string>();
  if (!now?.can) return null;
  const run = (what: Promise<Looks>) =>
    what.then(
      (looks) => {
        setError(undefined);
        setAsking(null);
        keepLooks(looks);
      },
      (e) => setError(problem(locale, e)),
    );
  const read = async (chosen: File) => {
    setError(undefined);
    try {
      const { look, left_out } = await simple.readThemeFile(await chosen.text(), locale);
      setDraft({ look, leftOut: left_out });
    } catch (e) {
      setError(problem(locale, e));
    }
  };
  return (
    <div className="hv-looks">
      <p className="hv-looks-soft">{t("looks.help")}</p>
      {now.looks.length > 0 && (
        <ul className="hv-looks-list">
          {now.looks.map((look) => {
            const mine = look.id === now.company;
            const may = now.can.save && (!mine || now.can.company);
            return (
              <li key={look.id}>
                <Dots colors={look.colors} />
                <span className="hv-looks-name">
                  {look.name}
                  {mine && <span className="hv-looks-soft"> {t("looks.companys")}</span>}
                </span>
                {asking === look.id ? (
                  <>
                    <span className="hv-looks-soft">{t("looks.delete_sure")}</span>
                    <button type="button" className="hv-looks-btn" onClick={() => run(simple.deleteLook(look.id, locale))}>
                      {t("looks.delete")}
                    </button>
                    <button type="button" className="hv-looks-btn" onClick={() => setAsking(null)}>
                      {t("action.cancel")}
                    </button>
                  </>
                ) : (
                  <span className="hv-looks-acts">
                    {now.can.company && (
                      <button type="button" className="hv-looks-btn" onClick={() => run(simple.companyLook(mine ? null : look.id, locale))}>
                        {t(mine ? "looks.stop" : "looks.use_all")}
                      </button>
                    )}
                    {may && (
                      <button type="button" className="hv-looks-btn" aria-label={t("looks.change_named", { name: look.name })} onClick={() => setDraft({ look })}>
                        {t("looks.change")}
                      </button>
                    )}
                    {may && (
                      <button type="button" className="hv-looks-btn" aria-label={t("looks.delete_named", { name: look.name })} onClick={() => setAsking(look.id)}>
                        {t("looks.delete")}
                      </button>
                    )}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {draft ? (
        <LookForm
          key={draft.look.id ?? draft.look.name}
          start={draft.look}
          leftOut={draft.leftOut}
          locale={locale}
          company={now.can.company && draft.look.id !== now.company}
          first={!now.company}
          done={(looks) => {
            if (looks) keepLooks(looks);
            setDraft(null);
          }}
        />
      ) : (
        now.can.save && (
          <span className="hv-looks-acts">
            <button type="button" className="hv-looks-btn" onClick={() => setDraft({ look: { name: "", colors: [] } })}>
              {t("looks.new")}
            </button>
            <button type="button" className="hv-looks-btn" onClick={() => file.current?.click()}>
              {t("looks.read")}
            </button>
          </span>
        )
      )}
      <input
        ref={file}
        type="file"
        accept=".json,application/json"
        hidden
        aria-label={t("looks.read")}
        onChange={(e) => {
          const chosen = e.target.files?.[0];
          if (chosen) void read(chosen);
          e.target.value = "";
        }}
      />
      {error && (
        <p className="hv-looks-wrong" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

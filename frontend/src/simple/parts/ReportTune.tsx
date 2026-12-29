import { useEffect, useState } from "react";
import { useCopy } from "../context";
import { columnLabel } from "../strings";
import type { ReportSection, SectionChoice } from "../types";
import Disclosure from "./Disclosure";
import Field from "./Field";

export const NAME_MAX = 120;
const ABOUT_MAX = 500;
const SHOWN = ["figure", "compared", "caveat", "chart", "table", "all_rows", "paper_rows", "lines", "checks", "ore"] as const;

export type Tune = (slug: string, choice: { [K in keyof SectionChoice]?: SectionChoice[K] | null }) => void;

/** Kept while it is typed, and handed over when the field is left. */
function Typed({ label, help, value, max, long, onSave }: { label: string; help?: string; value: string; max: number; long?: boolean; onSave: (v: string) => void }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  return (
    <div onBlur={() => text.trim() !== value.trim() && onSave(text.trim())}>
      <Field field={{ name: label, label, help, type: long ? "sentence" : "text" }} value={text} maxLength={max} onChange={setText} />
    </div>
  );
}

/** What one part of the report shows, folded away until somebody wants it otherwise. */
export default function ReportTune({ section, first, tune }: { section: ReportSection; first: boolean; tune: Tune }) {
  const { locale, t } = useCopy();
  const { can, usual, slug, columns = [] } = section;
  // A press shows at once, and the next one builds on it; the page comes after.
  const [pressed, setPressed] = useState<Partial<SectionChoice>>({});
  const kept = section.choices;
  useEffect(() => {
    setPressed((now) => Object.fromEntries(Object.entries(now).filter(([k, v]) => JSON.stringify(kept?.[k as keyof SectionChoice]) !== JSON.stringify(v))));
  }, [kept]);
  if (!kept || !can || !usual) return null;
  const choices = { ...kept, ...pressed };
  const set = (choice: Parameters<Tune>[1]) => tune(slug, choice);
  const tick = (choice: Partial<SectionChoice>) => {
    setPressed((now) => ({ ...now, ...choice }));
    set(choice);
  };
  // The bars say what the usual table would.
  const table = choices.table ?? (!!section.show_table || section.picture?.form !== "bars");
  const on = { ...choices, table };
  const may = { ...can, paper_rows: can.all_rows };
  // Drafts from before there was a choice do not say what is left out.
  const without = choices.without ?? [];
  const left = columns.filter((c) => !without.includes(c.name)).length;
  return (
    <div className="sv-noprint sv-tune">
      <Disclosure label={t("tune.title")} openLabel={t("tune.close")}>
        <Typed label={t("tune.name")} value={section.title} max={NAME_MAX} onSave={(title) => set({ title: title === usual.title ? null : title || null })} />
        {section.kind !== "tile" && (
          <Typed
            label={t("tune.about")}
            help={t("tune.about_help")}
            value={section.about ?? ""}
            max={ABOUT_MAX}
            long
            onSave={(about) => set({ about: about === usual.about ? null : about })}
          />
        )}
        <fieldset className="sv-tune-shown">
          <legend>{t("tune.shown")}</legend>
          {SHOWN.filter((k) => may[k] && ((k !== "all_rows" && k !== "paper_rows") || table) && (k !== "paper_rows" || !choices.all_rows)).map((k) => (
            <label key={k} className="sv-option">
              <input type="checkbox" checked={!!on[k]} onChange={(e) => tick({ [k]: e.target.checked })} />
              <span className="sv-option-name">{t(`tune.${k}`)}</span>
            </label>
          ))}
          {!first && (
            <label className="sv-option">
              <input type="checkbox" checked={choices.new_page} onChange={(e) => tick({ new_page: e.target.checked })} />
              <span className="sv-option-name">{t("tune.new_page")}</span>
            </label>
          )}
        </fieldset>
        {table && columns.length > 1 && (
          <fieldset className="sv-tune-shown">
            <legend>{t("tune.columns")}</legend>
            {columns.map((c) => {
              const shown = !without.includes(c.name);
              return (
                <label key={c.name} className="sv-option">
                  <input
                    type="checkbox"
                    checked={shown}
                    disabled={shown && left < 2}
                    onChange={(e) => tick({ without: e.target.checked ? without.filter((n) => n !== c.name) : [...without, c.name] })}
                  />
                  <span className="sv-option-name">{columnLabel(locale, c.name, c.label ?? undefined)}</span>
                </label>
              );
            })}
          </fieldset>
        )}
      </Disclosure>
    </div>
  );
}

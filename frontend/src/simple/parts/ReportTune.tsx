import { useEffect, useState } from "react";
import { useCopy } from "../context";
import type { ReportSection, SectionChoice } from "../types";
import Disclosure from "./Disclosure";
import Field from "./Field";

export const NAME_MAX = 120;
const ABOUT_MAX = 500;
const SHOWN = ["caveat", "chart", "table", "all_rows", "lines", "checks"] as const;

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
  const { t } = useCopy();
  const { choices, can, usual, slug } = section;
  if (!choices || !can || !usual) return null;
  const set = (choice: Parameters<Tune>[1]) => tune(slug, choice);
  // The bars say what the usual table would.
  const table = choices.table ?? (!!section.show_table || section.picture?.form !== "bars");
  const on = { ...choices, table };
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
          {SHOWN.filter((k) => can[k] && (k !== "all_rows" || table)).map((k) => (
            <label key={k} className="sv-option">
              <input type="checkbox" checked={on[k]} onChange={(e) => set({ [k]: e.target.checked })} />
              <span className="sv-option-name">{t(`tune.${k}`)}</span>
            </label>
          ))}
          {!first && (
            <label className="sv-option">
              <input type="checkbox" checked={choices.new_page} onChange={(e) => set({ new_page: e.target.checked })} />
              <span className="sv-option-name">{t("tune.new_page")}</span>
            </label>
          )}
        </fieldset>
      </Disclosure>
    </div>
  );
}

import { useState } from "react";
import ColorField, { ColorRow } from "../../looks/ColorField";
import { useLooks } from "../../looks/CompanyBrand";
import { AMOUNTS } from "../../looks/LooksPanel";
import { useCopy } from "../context";
import { FONT_NAMES, THEMES, THEME_NAMES, usualFont, type FontName, type Theme, type ThemeName } from "../themes";

interface Props {
  theme: Theme | null;
  change: (theme: Theme) => void;
  /** All there is to choose, for the engineer view. */
  full?: boolean;
}

const LOOK = "look:";
const HAVN = "none";

/** The look of the whole board. What is left out of `theme` is the company's, or how havn usually looks. */
export default function ThemePanel({ theme, change, full }: Props) {
  const { locale, t } = useCopy();
  const { base, ...now } = theme ?? {};
  const saved = useLooks();
  const company = saved?.looks.find((l) => l.id === saved.company);
  const others = saved?.looks.filter((l) => l.id !== saved.company) ?? [];
  const [own, setOwn] = useState(false);
  const colours = now.colors ?? base?.colors ?? [];
  // A theme is a whole: the colours chosen before it go.
  const pick = (value: string) =>
    change({
      font: now.font,
      face: now.face,
      amounts: now.amounts,
      ...(value === HAVN ? { look: HAVN } : value.startsWith(LOOK) ? { look: value.slice(LOOK.length) } : value ? { look: now.look, name: value as ThemeName } : {}),
    });
  return (
    <div className={full ? "hv-theme" : "sv-tile-look sv-theme"}>
      <label>
        <span>{t("theme.theme")}</span>
        <select className="sv-btn sv-btn-row" value={now.name ?? (now.look === HAVN ? (company ? HAVN : "") : now.look && now.look !== saved?.company ? LOOK + now.look : "")} onChange={(e) => pick(e.target.value)}>
          <option value="">{company ? t("looks.company_named", { name: company.name }) : t("theme.usual")}</option>
          {others.map((l) => (
            <option key={l.id} value={LOOK + l.id}>
              {l.name}
            </option>
          ))}
          {THEME_NAMES.map((name) => (
            <option key={name} value={name}>
              {t(`theme.${name}`)}
            </option>
          ))}
          {company && <option value={HAVN}>{t("looks.havn")}</option>}
        </select>
      </label>
      <label>
        <span>{t("theme.background")}</span>
        <ColorField
          settled
          className="sv-mixer"
          locale={locale}
          aria-label={t("theme.background")}
          colors={colours}
          value={now.background ?? (now.name ? THEMES[now.name].background : (base?.background ?? "#ffffff"))}
          onChange={(background) => change({ ...now, background })}
        />
      </label>
      {now.background && (
        <button type="button" className="sv-textlink sv-small" onClick={() => change({ ...now, background: undefined })}>
          {t("theme.no_background")}
        </button>
      )}
      <label>
        <span>{t("theme.font")}</span>
        <select className="sv-btn sv-btn-row" value={now.font ?? ""} onChange={(e) => change({ ...now, font: (e.target.value || undefined) as FontName | undefined })}>
          <option value="">{base?.font && !now.name ? base.font : now.name ? t("theme.font_theme") : t("theme.font_usual", { font: usualFont() })}</option>
          {FONT_NAMES.map((name) => (
            <option key={name} value={name}>
              {t(`font.${name}`)}
            </option>
          ))}
        </select>
      </label>
      {full && (
        <>
          <label>
            <span>{t("looks.face")}</span>
            <Named value={now.face ?? ""} hint={base?.font} save={(face) => change({ ...now, face: face || undefined, font: face ? undefined : now.font })} label={t("looks.face")} />
          </label>
          <label>
            <span>{t("look.amounts")}</span>
            <select className="sv-btn sv-btn-row" value={now.amounts ?? ""} onChange={(e) => change({ ...now, amounts: (e.target.value || undefined) as Theme["amounts"] })}>
              <option value="">{company?.amounts ? t("looks.amounts_company", { how: t(`look.amounts_${company.amounts}`) }) : t("look.amounts_whole")}</option>
              {AMOUNTS.map((a) => (
                <option key={a} value={a}>
                  {t(`look.amounts_${a}`)}
                </option>
              ))}
            </select>
          </label>
        </>
      )}
      {own || now.colors ? (
        <>
          <span className="sv-small">{t("looks.own")}</span>
          <ColorRow label={t("looks.own")} locale={locale} colors={colours} onChange={(colors) => change({ ...now, colors: colors.length ? colors : undefined })} />
          {now.colors && (
            <button
              type="button"
              className="sv-textlink sv-small"
              onClick={() => {
                setOwn(false);
                change({ ...now, colors: undefined });
              }}
            >
              {t("looks.own_none")}
            </button>
          )}
        </>
      ) : (
        <button type="button" className="sv-textlink sv-small" onClick={() => setOwn(true)}>
          {t("looks.own")}
        </button>
      )}
    </div>
  );
}

/** A name that is saved when somebody is done writing it. */
function Named({ value, hint, save, label }: { value: string; hint?: string; save: (name: string) => void; label: string }) {
  const [typed, setTyped] = useState(value);
  return (
    <input
      type="text"
      className="sv-btn sv-btn-row"
      maxLength={60}
      aria-label={label}
      value={typed}
      placeholder={hint}
      onChange={(e) => setTyped(e.target.value)}
      onBlur={() => typed.trim() !== value && save(typed.trim())}
      onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
    />
  );
}

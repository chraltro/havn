import { useEffect, useRef, useState } from "react";
import { useCopy } from "../context";
import { FONT_NAMES, THEMES, THEME_NAMES, type FontName, type Theme, type ThemeName } from "../themes";

interface Props {
  theme: Theme | null;
  change: (theme: Theme) => void;
}

/** The look of the whole board. What is left out of `theme` is how havn usually looks. */
export default function ThemePanel({ theme, change }: Props) {
  const { t } = useCopy();
  const now = theme ?? {};
  const field = useRef<HTMLInputElement>(null);
  const [colour, setColour] = useState(now.background ?? "");
  useEffect(() => setColour(now.background ?? ""), [now.background]);
  const send = useRef<(hex: string) => void>(() => {});
  send.current = (background) => change({ ...now, background });
  // Sent when the browser's own colour field is closed, and not for every shade passed on the way.
  useEffect(() => {
    const el = field.current!;
    const settled = () => send.current(el.value);
    el.addEventListener("change", settled);
    return () => el.removeEventListener("change", settled);
  }, []);
  return (
    <div className="sv-tile-look sv-theme">
      <label>
        <span>{t("theme.theme")}</span>
        <select
          className="sv-btn sv-btn-row"
          value={now.name ?? ""}
          // A theme is a whole: the colour chosen before it goes.
          onChange={(e) => change({ font: now.font, ...(e.target.value ? { name: e.target.value as ThemeName } : {}) })}
        >
          <option value="">{t("theme.usual")}</option>
          {THEME_NAMES.map((name) => (
            <option key={name} value={name}>
              {t(`theme.${name}`)}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span>{t("theme.background")}</span>
        <input
          ref={field}
          type="color"
          className="sv-mixer"
          value={colour || (now.name ? THEMES[now.name].background : "#ffffff")}
          onChange={(e) => setColour(e.target.value)}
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
          <option value="">{t(now.name ? "theme.font_theme" : "theme.font_usual")}</option>
          {FONT_NAMES.map((name) => (
            <option key={name} value={name}>
              {t(`font.${name}`)}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

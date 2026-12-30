import { useEffect, useState } from "react";
import { onClash, type Clash } from "../api";
import FocusTrap from "../FocusTrap";
import "./clash.css";

/*
 * Somebody else saved the same thing while it was open here. Whoever saves last sees both versions and chooses, in either
 * view and whatever it is that was saved: the request itself waits for the answer (api.ts).
 */

type Said = { nb: string; en: string };
const SAID: Record<string, Said> = {
  title: { nb: "{who} har endret dette", en: "{who} has changed this" },
  somebody: { nb: "Noen andre", en: "Somebody else" },
  text: { nb: "Det ble lagret mens du hadde siden åpen. Hvilken skal gjelde?", en: "It was saved while you had the page open. Which one do you want to keep?" },
  theirs: { nb: "Fra {who}", en: "From {who}" },
  yours: { nb: "Din", en: "Yours" },
  empty: { nb: "Tomt", en: "Empty" },
  removed: { nb: "Fjernet", en: "Removed" },
  kept: { nb: "Står der fortsatt", en: "Still there" },
  keep: { nb: "Behold den fra {who}", en: "Keep the one from {who}" },
  mine: { nb: "Bruk min", en: "Use mine" },
  look: { nb: "Dere har valgt hver deres.", en: "You have each chosen your own." },
};
/** What was changed, by the name it has in the request. Anything else is how it looks. */
const WHAT: Record<string, Said> = {
  title: { nb: "Navn", en: "Name" },
  name: { nb: "Navn", en: "Name" },
  label: { nb: "Navn", en: "Name" },
  text: { nb: "Tekst", en: "Text" },
  "config.content": { nb: "Tekst", en: "Text" },
  description: { nb: "Beskrivelse", en: "Description" },
  summary: { nb: "Sammendrag", en: "Summary" },
  comment: { nb: "Kommentar", en: "Comment" },
  company: { nb: "Firmanavn", en: "Company name" },
  period: { nb: "Periode", en: "Period" },
  answers: { nb: "Hva rapporten viser", en: "What the report shows" },
  form: { nb: "Diagram", en: "Chart" },
  chart_type: { nb: "Diagram", en: "Chart" },
  widget_type: { nb: "Diagram", en: "Chart" },
  sql_query: { nb: "Spørring", en: "Query" },
  filters: { nb: "Filtre", en: "Filters" },
  pages: { nb: "Sider", en: "Pages" },
  there: { nb: "Figuren", en: "The figure" },
  words: { nb: "Ord", en: "Word" },
  groups: { nb: "Kontogruppe", en: "Account group" },
  smallest_group: { nb: "Minste gruppe som vises", en: "Smallest group shown" },
  schedule: { nb: "Når den sendes", en: "When it is sent" },
  recipients: { nb: "Mottakere", en: "Recipients" },
  message: { nb: "Melding", en: "Message" },
  subject: { nb: "Emne", en: "Subject" },
  settings: { nb: "Innstilling", en: "Setting" },
};
const FORMS: Record<string, Said> = {
  figure: { nb: "Tall", en: "Figure" },
  line: { nb: "Linje", en: "Line" },
  lines: { nb: "En linje per navn", en: "A line per name" },
  column: { nb: "Søyler", en: "Columns" },
  combo: { nb: "Søyler med linje", en: "Columns with a line" },
  stacked: { nb: "Stablede søyler", en: "Stacked columns" },
  grouped: { nb: "Søyler side om side", en: "Columns side by side" },
  stacked100: { nb: "Andeler over tid", en: "Shares over time" },
  bars: { nb: "Stolper", en: "Bars" },
  pie: { nb: "Kakediagram", en: "Pie chart" },
  table: { nb: "Tabell", en: "Table" },
};
const LOOK: Said = { nb: "Utseende", en: "Look" };
const SETTINGS = new Set(["week_starts", "plan_first", "payments", "commit_answers", "enabled", "formats", "condition", "parameters", "dashboard_id", "widget_id"]);

/** Whether a value can be read by a person as it stands. */
const readable = (what: string, v: unknown) => v === null || typeof v === "number" || (typeof v === "string" && !what.startsWith("config.")) || what === "config.content";

export default function ClashDialog() {
  const [asked, setAsked] = useState<{ clash: Clash; answer: (mine: boolean) => void } | null>(null);
  useEffect(() => onClash((clash) => new Promise<boolean>((answer) => setAsked({ clash, answer }))), []);
  if (!asked) return null;
  const lang = document.documentElement.lang.startsWith("nb") ? "nb" : "en";
  const { clash } = asked;
  const who = clash.who && clash.who !== "local" ? clash.who : SAID.somebody[lang];
  const say = (key: string) => SAID[key][lang].replace("{who}", key === "title" ? who : clash.who && clash.who !== "local" ? who : who.toLowerCase());
  const choose = (mine: boolean) => {
    setAsked(null);
    asked.answer(mine);
  };
  const shown = (what: string, v: unknown) => {
    if (what === "there") return say(v ? "kept" : "removed");
    if (v === null || v === "") return say("empty");
    if (what === "form") return FORMS[String(v)]?.[lang] ?? String(v);
    return String(v);
  };
  const rows = clash.changes.map((c) => {
    const [what, about] = c.what.split(/:(.*)/s);
    const known = WHAT[what] ?? (SETTINGS.has(what) ? WHAT.settings : LOOK);
    return { ...c, what, name: [known[lang], c.of || (what === "comment" ? "" : about)].filter(Boolean).join(": "), plain: what === "there" || (readable(what, c.theirs) && readable(what, c.yours) && known !== LOOK && !["chart_type", "widget_type", "answers", "schedule"].includes(what)) };
  });
  // Ten settings of one look are one choice.
  const lines = rows.filter((r, i) => r.plain || rows.findIndex((x) => !x.plain && x.name === r.name) === i);
  return (
    <FocusTrap labelledBy="havn-clash" className="clash-over" style={undefined} onClick={undefined} onEscape={() => choose(false)}>
      <div className="clash">
        <h2 id="havn-clash">{say("title")}</h2>
        <p>{say("text")}</p>
        {lines.map((r) => (
          <section key={r.what + r.name}>
            <h3>{r.name}</h3>
            {r.plain ? (
              <dl>
                <div>
                  <dt>{say("theirs")}</dt>
                  <dd>{shown(r.what, r.theirs)}</dd>
                </div>
                <div>
                  <dt>{say("yours")}</dt>
                  <dd>{shown(r.what, r.yours)}</dd>
                </div>
              </dl>
            ) : (
              <p>{say("look")}</p>
            )}
          </section>
        ))}
        <div className="clash-choice">
          <button type="button" onClick={() => choose(false)}>
            {say("keep")}
          </button>
          <button type="button" className="clash-mine" onClick={() => choose(true)}>
            {say("mine")}
          </button>
        </div>
      </div>
    </FocusTrap>
  );
}

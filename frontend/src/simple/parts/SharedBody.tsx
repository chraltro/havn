import { useContext } from "react";
import { InsideContext, useCopy } from "../context";
import { usePaper } from "../../print/Paper";
import { simpleBoard } from "../../print/simpleBoard";
import { BrandContext, type Brand } from "../../charts/brand";
import { laidOut, type Dashboard } from "../dashboards";
import { dateText, moment } from "../format";
import { drawsNames, openedWith, figureText, headlineSentence, openingLines } from "../summary";
import { hasBackground, themed } from "../themes";
import type { Chart, Explanation as Text, Headline, SharedReportData, Table } from "../types";
import { Caveat } from "./Basis";
import DataTable from "./DataTable";
import Download from "./Download";
import Disclosure from "./Disclosure";
import Explanation from "./Explanation";
import Heading from "./Heading";
import Logo, { LogoPicture } from "./Logo";
import { usePeriodSpan } from "./PeriodPicker";
import Opening from "./Opening";
import PageChecked from "./PageChecked";
import ReportBody from "./ReportBody";
import ResultChart from "./ResultChart";
import Samples, { samplesText } from "./Samples";
import { Figure } from "./ResultView";
import { useAllChecked } from "./Tile";
import BoardPages from "./BoardPages";

export interface SharedAnswer extends Follows {
  kind: "answer";
  title: string;
  caveat: string | null;
  explanation: Text | null;
  headline: Headline | null;
  table: Table;
  chart: Chart | null;
  updated_at: string | null;
  /** The stretch of time its numbers are of. */
  time?: string | null;
  samples?: string[];
}

/** A page that follows the data says so, and one whose numbers were kept says from when (`kept_from`). */
type Follows = {
  kept_from?: string | null;
  /** Others now than those that were kept. */
  moved?: boolean;
  /** Newer data has been loaded, and the numbers are of what was there before. */
  waits?: boolean;
};

export type SharedDashboard = { kind: "dashboard" } & Follows & Pick<Dashboard, "title" | "period" | "tiles" | "own_colours" | "theme" | "samples" | "signed" | "pages" | "arranged" | "places" | "said">;

/** The logo comes along where the reader has no login to fetch it with. */
export type Shared = (SharedAnswer | SharedDashboard | ({ kind: "report" } & SharedReportData)) & { logo?: string | null; company?: string | null; look?: Brand | null };

/** That the numbers are old, which is read before they are. */
function Old({ of }: { of: Follows }) {
  const { locale, t } = useCopy();
  if (!of.moved && !of.waits) return null;
  return <p className="sv-cap">{of.moved ? t("shared.moved", { date: dateText(locale, of.kept_from!) }) : t("shared.waits")}</p>;
}

/** Whether two who look on different days see the same. */
function Moves({ of }: { of: Follows }) {
  const { locale, t } = useCopy();
  if (of.moved || of.waits) return null;
  return <p className="sv-small">{of.kept_from ? t("shared.kept", { date: dateText(locale, of.kept_from) }) : t("shared.follows")}</p>;
}

function Answer({ page }: { page: SharedAnswer }) {
  const { locale, t } = useCopy();
  const { headline, table, chart } = page;
  const opening = openedWith(locale, headline);
  const rows = (
    <>
      <DataTable table={table} label={page.title} openColumn={null} canOpen={() => false} onOpen={() => {}} asked={chart} />
      <Download title={page.title} table={table} about={[...(opening ? openingLines(opening) : [headline && figureText(locale, headline)]), page.caveat]} />
    </>
  );
  const asTable = chart?.type === "table" && !headline?.impossible;
  return (
    <>
      <Heading name={page.title} />
      {page.time && <p className="sv-over sv-over-under">{page.time}</p>}
      <Old of={page} />
      <article className="sv-panel">
        {opening ? (
          <>
            <Opening of={opening} label={page.title} bare={chart?.type !== "table" && drawsNames(opening, headline?.picture)} />
            {page.explanation && <Explanation text={page.explanation} fallback={null} />}
          </>
        ) : headline && (
          <>
            <Figure headline={headline} />
            {headline.impossible ? (
              <p className="sv-cap">{t("figure.impossible")}</p>
            ) : (
              <Explanation text={page.explanation} fallback={headlineSentence(locale, headline, table.columns.map((c) => c.name))} />
            )}
          </>
        )}
        <Caveat text={page.caveat} />
        {asTable ? <div className="sv-chart">{rows}</div> : !headline?.impossible && <ResultChart headline={headline} table={table} chart={chart} title={page.title} />}
        {headline?.covers && <p className="sv-small">{headline.covers}</p>}
        {!asTable && (
          <div className="sv-folds">
            <Disclosure label={t("answer.rows")} openLabel={t("answer.rows_close")} open={!headline || headline.value === null}>
              {rows}
            </Disclosure>
          </div>
        )}
        <Samples names={page.samples} />
        {page.updated_at && <p className="sv-small">{t("shared.updated", { when: moment(locale, page.updated_at) })}</p>}
        <Moves of={page} />
      </article>
    </>
  );
}

function Board({ page }: { page: SharedDashboard }) {
  const said = usePeriodSpan()(page.period);
  const checked = useAllChecked()(page.tiles);
  const { locale, t } = useCopy();
  // What the sender looks at before it is shared is on a page of its own.
  const preview = useContext(InsideContext);
  const [paper] = usePaper(locale, () => (preview ? null : simpleBoard(locale, laidOut(page), { said, foot: [checked, samplesText(t, page.samples)] })));
  return (
    <div className="sv-dash">
      {paper}
      <Heading name={page.title} />
      <p className="sv-period">{[said, ...(page.said ?? [])].join(" · ")}</p>
      <Old of={page} />
      <div className={`sv-wide${hasBackground(page.theme) ? " sv-themed" : ""}`} style={themed(page.theme)}>
        <BoardPages board={laidOut(page)} quiet />
      </div>
      {checked && <p className="sv-front-checked sv-small">{checked}</p>}
      {page.signed?.holds && <PageChecked tiles={page.tiles} signed={page.signed} />}
      <Moves of={page} />
      <Samples names={page.samples} />
    </div>
  );
}

/** What somebody with a link sees: the same on their page and in what the sender looks at first. */
export default function SharedBody({ page }: { page: Shared }) {
  if (page.kind === "dashboard") return <Opened page={page} />;
  // Nobody has said how the company looks where the reader comes from: the page says it.
  return (
    <BrandContext.Provider value={page.look ?? null}>
      <Opened page={page} />
    </BrandContext.Provider>
  );
}

function Opened({ page }: { page: Shared }) {
  if (page.kind === "report") return <ReportBody report={page} logo={page.logo} ready />;
  return (
    <>
      <div className="sv-from">
        {page.logo === undefined ? <Logo /> : <LogoPicture src={page.logo} />}
        {page.company && <p>{page.company}</p>}
      </div>
      {page.kind === "answer" ? <Answer page={page} /> : <Board page={page} />}
    </>
  );
}

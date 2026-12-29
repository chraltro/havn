import { useCopy } from "../context";
import type { Dashboard } from "../dashboards";
import { when } from "../format";
import { figureText, headlineSentence } from "../summary";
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
import ReportBody from "./ReportBody";
import ResultChart from "./ResultChart";
import Samples from "./Samples";
import { Figure } from "./ResultView";
import { useAllChecked } from "./Tile";
import TileGrid from "./TileGrid";

export interface SharedAnswer {
  kind: "answer";
  title: string;
  caveat: string | null;
  explanation: Text | null;
  headline: Headline | null;
  table: Table;
  chart: Chart | null;
  updated_at: string | null;
  samples?: string[];
}

export type SharedDashboard = { kind: "dashboard" } & Pick<Dashboard, "title" | "period" | "tiles" | "own_colours" | "theme" | "samples">;

/** The logo comes along where the reader has no login to fetch it with. */
export type Shared = (SharedAnswer | SharedDashboard | ({ kind: "report" } & SharedReportData)) & { logo?: string | null };

function Answer({ page }: { page: SharedAnswer }) {
  const { locale, t } = useCopy();
  const { headline, table, chart } = page;
  const rows = (
    <>
      <DataTable table={table} label={page.title} openColumn={null} canOpen={() => false} onOpen={() => {}} asked={chart} />
      <Download title={page.title} table={table} about={[headline && figureText(locale, headline), headline?.said, page.caveat]} />
    </>
  );
  const asTable = chart?.type === "table" && !headline?.impossible;
  return (
    <>
      <Heading name={page.title} />
      <article className="sv-panel">
        {headline && (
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
        {asTable ? <div className="sv-chart">{rows}</div> : !headline?.impossible && <ResultChart headline={headline} table={table} chart={chart} />}
        {headline?.covers && <p className="sv-small">{headline.covers}</p>}
        {!asTable && (
          <div className="sv-folds">
            <Disclosure label={t("answer.rows")} openLabel={t("answer.rows_close")} open={!headline || headline.value === null}>
              {rows}
            </Disclosure>
          </div>
        )}
        <Samples names={page.samples} />
        {page.updated_at && <p className="sv-small">{t("shared.updated", { when: when(locale, page.updated_at) })}</p>}
      </article>
    </>
  );
}

function Board({ page }: { page: SharedDashboard }) {
  const said = usePeriodSpan()(page.period);
  const checked = useAllChecked()(page.tiles);
  return (
    <div className="sv-dash">
      <Heading name={page.title} />
      <p className="sv-period">{said}</p>
      <div className={`sv-wide${hasBackground(page.theme) ? " sv-themed" : ""}`} style={themed(page.theme)}>
        <TileGrid tiles={page.tiles} colours={page.own_colours} edits={null} quiet />
      </div>
      {checked && <p className="sv-front-checked sv-small">{checked}</p>}
      <Samples names={page.samples} />
    </div>
  );
}

/** What somebody with a link sees: the same on their page and in what the sender looks at first. */
export default function SharedBody({ page }: { page: Shared }) {
  if (page.kind === "report") return <ReportBody report={page} logo={page.logo} ready />;
  return (
    <>
      {page.logo === undefined ? <Logo /> : <LogoPicture src={page.logo} />}
      {page.kind === "answer" ? <Answer page={page} /> : <Board page={page} />}
    </>
  );
}

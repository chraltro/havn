import { useState } from "react";
import { useCopy } from "../context";
import { dashboards, listKey, type DashboardCard, type DashboardList } from "../dashboards";
import ActionBar from "../parts/ActionBar";
import Button from "../parts/Button";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import { navigate } from "../route";
import { start } from "../start";
import { useLoad } from "./useLoad";

const NAMED = 3;

function Contents({ card }: { card: DashboardCard }) {
  const { t } = useCopy();
  const { contents } = card;
  if (!contents.length) return <>{t("dash.contents_none")}</>;
  if (contents.length <= NAMED + 1) return <>{contents.join(", ")}</>;
  return <>{t("dash.contents", { names: contents.slice(0, NAMED).join(", "), count: contents.length - NAMED })}</>;
}

export default function Dashboards() {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad<DashboardList>(() => dashboards.list(locale), [locale], () => listKey(locale));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  if (!data) return <LoadState failure={failure} retry={reload} />;

  const create = async () => {
    setBusy(true);
    try {
      const made = await dashboards.create(t("dash.first_name"), null, locale);
      navigate(`/simple/d/${encodeURIComponent(made.id)}`);
    } catch (e) {
      setNote((e as Error).message);
      setBusy(false);
    }
  };
  const make = async () => {
    setBusy(true);
    try {
      await start("new_dashboard", locale);
    } catch (e) {
      setNote((e as Error).message);
      setBusy(false);
    }
  };
  const none = !data.dashboards.length;
  const emptyOne = data.can.change && data.answers.length > 0 && (
    <Button disabled={busy} onClick={create}>
      {t("dash.new")}
    </Button>
  );
  const madeOne = data.can.build && (
    <Button kind="primary" disabled={busy} onClick={make}>
      {t("dash.make")}
    </Button>
  );
  // In the text the one to press comes first, in the bar it is outermost.
  const actions = none ? <>{madeOne}{emptyOne}</> : <>{emptyOne}{madeOne}</>;
  return (
    <div className="sv-page">
      <Heading name={t("dash.title")}>{none ? t("dash.none") : undefined}</Heading>
      {none ? (
        <p className="sv-lead">
          {t("dash.none_text")} {!data.answers.length && t("dash.need_answer")}
        </p>
      ) : (
        <ul className="sv-rows sv-dashlist">
          {data.dashboards.map((d) => (
            <li key={d.id}>
              <Link className="sv-option" href={`/simple/d/${encodeURIComponent(d.id)}`}>
                <span className="sv-option-name">{d.title}</span>
                <span className="sv-option-text">
                  <Contents card={d} />
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {none ? (
        <>
          {note && (
            <p className="sv-error" role="alert">
              {note}
            </p>
          )}
          <p className="sv-actions">{actions}</p>
        </>
      ) : (
        <ActionBar note={note ?? undefined}>{actions}</ActionBar>
      )}
    </div>
  );
}

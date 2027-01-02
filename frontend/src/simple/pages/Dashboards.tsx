import { useState } from "react";
import { when } from "../format";
import { useCopy } from "../context";
import { dashboards, listKey, type DashboardCard, type DashboardList } from "../dashboards";
import Button from "../parts/Button";
import DeleteBoard from "../parts/DeleteBoard";
import Disclosure from "../parts/Disclosure";
import GrowingName from "../parts/GrowingName";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import More from "../parts/More";
import PageTitle from "../parts/PageTitle";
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
  const { locale, t, why } = useCopy();
  const { data, failure, reload } = useLoad<DashboardList>(() => dashboards.list(locale), [locale], () => listKey(locale));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [naming, setNaming] = useState<string | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [gone, setGone] = useState<string | null>(null);
  if (!data) return <LoadState failure={failure} retry={reload} />;

  const create = async () => {
    setBusy(true);
    try {
      const made = await dashboards.create(t("dash.first_name"), null, locale);
      navigate(`/simple/d/${encodeURIComponent(made.id)}`);
    } catch (e) {
      setNote(why(e));
      setBusy(false);
    }
  };
  const make = async (what: "new_source" | "new_dashboard", known = {}) => {
    setBusy(true);
    try {
      await start(what, locale, known);
    } catch (e) {
      setNote(why(e));
      setBusy(false);
    }
  };
  /** One change to a board in the list, which is then read again. */
  const change = async (call: () => Promise<unknown>) => {
    setNote(null);
    try {
      await call();
      await reload();
    } catch (e) {
      setNote(why(e));
    }
  };
  const copy = async (id: string) => {
    try {
      const made = await dashboards.copy(id, locale);
      navigate(`/simple/d/${encodeURIComponent(made.id)}`);
    } catch (e) {
      setNote(why(e));
    }
  };
  const bin = data.bin ?? [];
  const justGone = bin.find((x) => x.id === (gone ?? (window.history.state as { deleted?: string } | null)?.deleted));
  const takeOut = async (id: string) => {
    setBusy(true);
    try {
      const back = await dashboards.takeOut(id, locale);
      navigate(`/simple/d/${encodeURIComponent(back.id)}`);
    } catch (e) {
      setNote(why(e));
      setBusy(false);
    }
  };
  const deleted = bin.length > 0 && (
    <div className="sv-folds">
      <Disclosure label={t("bin.title", { count: bin.length })}>
        <p className="sv-small">{t("bin.text")}</p>
        <ul className="sv-rows">
          {bin.map((x) => (
            <li key={x.id}>
              <span>
                {x.title}
                <span className="sv-small"> {t("bin.until", { when: when(locale, x.until) })}</span>
              </span>
              <Button small disabled={busy} aria-label={t("bin.back_named", { title: x.title })} onClick={() => takeOut(x.id)}>
                {t("bin.back")}
              </Button>
            </li>
          ))}
        </ul>
      </Disclosure>
    </div>
  );
  const none = !data.dashboards.length;
  const bare = data.has_data === false;
  const emptyOne = data.can.change && data.answers.length > 0 && (
    <Button disabled={busy} onClick={create}>
      {t("dash.new")}
    </Button>
  );
  const madeOne = data.can.build && (
    <Button kind="primary" disabled={busy} onClick={() => (bare ? make("new_source") : make("new_dashboard", { at_once: true }))}>
      {t(bare ? "dash.connect" : "dash.make")}
    </Button>
  );
  const described = data.can.build && !bare && (
    <Button disabled={busy} onClick={() => make("new_dashboard")}>
      {t("dash.describe")}
    </Button>
  );
  const ways = [
    data.can.build && !bare && { label: t("dash.make"), says: t("dash.make_says"), off: busy, onPick: () => make("new_dashboard", { at_once: true }) },
    data.can.build && !bare && { label: t("dash.describe"), says: t("dash.describe_says"), off: busy, onPick: () => make("new_dashboard") },
    data.can.change && data.answers.length > 0 && { label: t("dash.new"), says: t("dash.new_says"), off: busy, onPick: create },
  ].filter((x) => !!x);
  return (
    <div className="sv-page">
      <PageTitle name={t("dash.title")} says={none ? t("dash.none") : undefined} problem={note}>
        {!none && (ways.length ? <More label={t("dash.another")} off={busy} items={ways} /> : madeOne)}
      </PageTitle>
      {justGone && (
        <p role="status">
          {t("bin.gone", { title: justGone.title })}{" "}
          <button type="button" className="sv-textlink" disabled={busy} onClick={() => takeOut(justGone.id)}>
            {t("tile.undo")}
          </button>
        </p>
      )}
      {none ? (
        <p className="sv-lead">
          {t("dash.none_text")} {bare && t("dash.need_data")}
        </p>
      ) : (
        <ul className="sv-rows sv-dashlist">
          {data.dashboards.map((d) => (
            <li key={d.id}>
              {naming === d.id ? (
                <GrowingName
                  className="sv-tile-name"
                  label={t("dash.name")}
                  name={d.title}
                  maxLength={80}
                  autoFocus
                  save={(title) => change(() => dashboards.change(d.id, { title }, locale))}
                  done={() => setNaming(null)}
                />
              ) : (
              <Link className="sv-option" href={`/simple/d/${encodeURIComponent(d.id)}`}>
                <span className="sv-option-name">{d.title}</span>
                <span className="sv-option-text">
                  <Contents card={d} />
                </span>
              </Link>
              )}
              {data.can.change && naming !== d.id && (
                <More
                  about={d.title}
                  items={[
                    { label: t("dash.rename"), onPick: () => setNaming(d.id) },
                    { label: t("dash.copy"), onPick: () => copy(d.id) },
                    { label: t("dash.delete"), danger: true, onPick: () => setAsking(d.id) },
                  ]}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {!none && deleted}
      {none ? (
        <>
          <p className="sv-actions">
            {madeOne}
            {described}
            {emptyOne}
          </p>
          {deleted}
        </>
      ) : (
        asking && (
        <DeleteBoard
          key={asking}
          id={asking}
          title={data.dashboards.find((d) => d.id === asking)?.title}
          keep={() => setAsking(null)}
          gone={() => {
            setGone(asking);
            setAsking(null);
            reload();
          }}
          failed={(e) => {
            setNote(why(e));
            setAsking(null);
          }}
        />
        )
      )}
    </div>
  );
}

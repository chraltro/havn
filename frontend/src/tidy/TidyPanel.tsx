import { useCallback, useEffect, useRef, useState } from "react";
import { notifyFilesChanged } from "../filesChanged";
import Waiting from "../Waiting";
import { whole } from "../simple/format";
import { problem } from "../simple/problems";
import { tr, type StringId } from "../simple/strings";
import type { Locale } from "../simple/types";
import { tidy, type Group, type How, type Tidy, type Unused } from "./api";
import MergeCard from "./MergeCard";
import { listed, telling, together } from "./say";
import "./tidy.css";

type Say = (id: StringId, values?: Record<string, string | number>) => string;
type Act = (doing: () => Promise<unknown>) => Promise<void>;
const HOWS: How[] = ["as_now", "everywhere", "nowhere"];

function Members({ group, t, locale }: { group: Group; t: Say; locale: Locale }) {
  return (
    <table className="hv-tidy-models">
      <thead>
        <tr>
          <th>{t("tidy.model")}</th>
          <th data-number>{t("tidy.rows")}</th>
          <th>{t("tidy.read_by")}</th>
          <th>{t("tidy.used_in")}</th>
        </tr>
      </thead>
      <tbody>
        {group.models.map((m) => (
          <tr key={m.name}>
            <td>
              <strong>{m.name}</strong>
              {m.about && <small>{m.about}</small>}
            </td>
            <td data-label={t("tidy.rows")} data-number>{whole(locale, m.rows)}</td>
            <td data-label={t("tidy.read_by")}>{m.readers.join(", ")}</td>
            <td data-label={t("tidy.used_in")}>{[...new Set(m.uses.map((u) => u.name))].join(", ")}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

interface Of {
  t: Say;
  locale: Locale;
  busy: boolean;
  act: Act;
}

/** A group and its merge. When the merge is there the group is gone, and the card stays the same one: a press on it is not lost. */
function Place({ group, session, data, onChanged, ...of }: Of & { group?: Group; session?: string; data: Tidy; onChanged: (built: boolean) => void }) {
  return (
    <section className="hv-tidy-group" aria-label={group && listed(of.locale, group.models.map((m) => m.name))}>
      {group && <Alike group={group} data={data} {...of} />}
      {session && <MergeCard key={session} id={session} locale={of.locale} onChanged={onChanged} />}
    </section>
  );
}

/** How the models of a group go together, and what is to be decided before a merge is asked for. */
function Alike({ group, data, t, locale, busy, act }: Of & { group: Group; data: Tidy }) {
  const [choices, setChoices] = useState<Record<string, How>>({});
  const names = group.models.map((m) => m.name);
  const decided = Object.fromEntries(Object.entries(choices).filter(([, how]) => how !== "as_now"));
  return (
    <>
      <Members group={group} t={t} locale={locale} />
      {telling(group.pairs).map((p) => <p key={p.models.join("+")}>{together(locale, p)}</p>)}
      {!group.session && group.conditions.map((c) => (
        <div key={c.id} className="hv-tidy-condition">
          <p>{t(c.in.length > 1 ? "tidy.only_have" : "tidy.only_has", { models: listed(locale, c.in) })}</p>
          <code>{c.sql}</code>
          {c.can_change && data.can_merge && !group.own_rules.length && (
            <label>
              {t("tidy.holds_for")}
              <select value={choices[c.id] ?? "as_now"} disabled={busy} onChange={(e) => setChoices({ ...choices, [c.id]: e.target.value as How })}>
                {HOWS.map((how) => <option key={how} value={how}>{t(`tidy.${how}`)}</option>)}
              </select>
            </label>
          )}
        </div>
      ))}
      {!group.session && (
        <>
          {Object.keys(decided).length > 0 && <p className="hv-tidy-soft">{t("tidy.can_move")}</p>}
          {group.own_rules.length > 0 && <p className="hv-tidy-soft">{t("tidy.own_rules", { models: listed(locale, group.own_rules) })}</p>}
          <span className="hv-tidy-acts">
            {data.can_merge && !group.own_rules.length && (
              <button type="button" className="hv-looks-btn hv-looks-main" disabled={busy} onClick={() => act(() => tidy.merge(names, decided, locale))}>{t("tidy.suggest")}</button>
            )}
            <button type="button" className="hv-looks-btn" disabled={busy} onClick={() => act(() => tidy.apart(group.id, true))}>{t("tidy.apart")}</button>
          </span>
        </>
      )}
    </>
  );
}

function Nobody({ model, t, locale, busy, act, remove }: Of & { model: Unused; remove: (model: string) => Promise<void> }) {
  const [sure, setSure] = useState(false);
  return (
    <li>
      <span>
        <strong>{model.name}</strong> <small>{model.rows === null ? t("tidy.not_built") : t("tidy.count_rows", { count: whole(locale, model.rows) })}</small>
        {model.about && <small className="hv-tidy-about">{model.about}</small>}
      </span>
      {sure ? (
        <span className="hv-tidy-acts" role="group" aria-label={t("tidy.remove_sure", { model: model.name })}>
          <span>{t("tidy.remove_sure", { model: model.name })}</span>
          <button type="button" className="hv-looks-btn" autoFocus disabled={busy} onClick={() => setSure(false)}>{t("tidy.keep")}</button>
          <button type="button" className="hv-looks-btn hv-tidy-danger" disabled={busy} onClick={() => act(() => remove(model.name))}>{t("tidy.remove_yes")}</button>
        </span>
      ) : (
        <button type="button" className="hv-looks-btn" aria-label={`${t("tidy.remove")} ${model.name}`} disabled={busy} onClick={() => setSure(true)}>{t("tidy.remove")}</button>
      )}
    </li>
  );
}

interface Props {
  locale: Locale;
  /** There are other models and tables than before, and the page shows both elsewhere. */
  onBuilt?: () => void;
}

/** Models that could be one, and models nobody reads (engine/tidy). */
export default function TidyPanel({ locale, onBuilt }: Props) {
  const t: Say = useCallback((id, values) => tr(locale, id, values), [locale]);
  const [data, setData] = useState<Tidy>();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  // Which group each merge was of.
  const [was, setWas] = useState<Record<string, string>>({});
  const load = useCallback(() => tidy.found().then((now) => {
    setWas((had) => ({ ...had, ...Object.fromEntries(now.groups.flatMap((g) => (g.session ? [[g.session.id, g.id]] : []))) }));
    setData(now);
  }), []);
  const again = useCallback(() => {
    load().catch((e) => setError(problem(locale, e)));
  }, [load, locale]);
  useEffect(again, [again]);
  const tell = useRef(onBuilt);
  tell.current = onBuilt;
  const changed = useCallback((built: boolean) => {
    again();
    if (built) tell.current?.();
  }, [again]);
  const remove = async (model: string) => {
    await tidy.remove(model);
    notifyFilesChanged([]);
    tell.current?.();
  };

  const act: Act = async (doing) => {
    setBusy(true);
    setError(undefined);
    try {
      await doing();
      await load();
    } catch (e) {
      setError(problem(locale, e));
    } finally {
      setBusy(false);
    }
  };

  if (!data) return error ? <p role="alert" className="hv-tidy-error">{error}</p> : <Waiting label={t("tidy.title")} lines={6} />;
  const groups = data.groups.filter((g) => !g.apart || g.session);
  const apart = data.groups.filter((g) => g.apart && !g.session);
  const of = { t, locale, busy, act, data, onChanged: changed };
  const places = [
    ...data.sessions.map((s) => ({ key: groups.some((g) => g.id === was[s.id]) ? s.id : (was[s.id] ?? s.id), session: s.id, group: undefined })),
    ...groups.map((g) => ({ key: g.id, session: g.session?.id, group: g })),
  ];
  return (
    <div className="hv-tidy">
      <p className="hv-tidy-lead">{t(groups.length ? "tidy.lead" : data.compared > 1 ? "tidy.none" : "tidy.nothing_yet", { count: data.compared })}</p>
      {groups.length > 0 && !data.can_merge && <p className="hv-tidy-lead">{t("tidy.no_model")}</p>}
      {error && <p role="alert" className="hv-tidy-error">{error}</p>}
      {places.map(({ key, ...place }) => <Place key={key} {...place} {...of} />)}
      {data.unclear.length > 0 && <p className="hv-tidy-soft">{t("tidy.unclear", { models: listed(locale, data.unclear) })}</p>}
      {!data.all_seen && <p className="hv-tidy-soft">{t("tidy.not_all")}</p>}
      {apart.length > 0 && (
        <details>
          <summary>{t("tidy.apart_list", { count: apart.length })}</summary>
          <ul className="hv-tidy-list">
            {apart.map((g) => (
              <li key={g.id}>
                <span>{listed(locale, g.models.map((m) => m.name))}</span>
                <button type="button" className="hv-looks-btn" disabled={busy} onClick={() => act(() => tidy.apart(g.id, false))}>{t("tidy.back")}</button>
              </li>
            ))}
          </ul>
        </details>
      )}
      {data.unused.length > 0 && (
        <section aria-labelledby="hv-tidy-unused">
          <h3 id="hv-tidy-unused">{t("tidy.unused")}</h3>
          <p className="hv-tidy-lead">{t("tidy.unused_text")}</p>
          <ul className="hv-tidy-list">
            {data.unused.map((m) => <Nobody key={m.name} model={m} t={t} locale={locale} busy={busy} act={act} remove={remove} />)}
          </ul>
        </section>
      )}
    </div>
  );
}

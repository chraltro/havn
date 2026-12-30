import { useId, useState } from "react";
import { simple } from "../../simple/api";
import { useCopy } from "../../simple/context";
import { whole } from "../../simple/format";
import ActionBar from "../../simple/parts/ActionBar";
import Button, { ButtonLink } from "../../simple/parts/Button";
import Field from "../../simple/parts/Field";
import Heading from "../../simple/parts/Heading";
import LoadState from "../../simple/parts/LoadState";
import { pageKey, seen } from "../../simple/seen";
import type { SeenTable, SeesPage } from "../../simple/types";
import { useLoad } from "../../simple/pages/useLoad";

/** Which rows of each source one person sees. */
export default function PersonSees({ username }: { username: string }) {
  const { locale, t, why } = useCopy();
  const { data, setData, failure, reload } = useLoad(() => simple.sees(username, locale), [username, locale], () => pageKey("sees", locale, username));
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string>();
  if (!data) return <LoadState failure={failure} retry={reload} />;
  const { name } = data;
  const hold = async () => {
    setError(undefined);
    try {
      await simple.onlySimple(username);
      reload();
    } catch (e) {
      setError(why(e));
    }
  };
  return (
    <div className="sv-page">
      <Heading name={t("sees.title", { name })} />
      <p className="sv-lead">{data.free ? t(`sees.free_${data.free}`, { name }) : t("sees.text")}</p>
      {data.free === "code" && (
        <p className="sv-usual">
          <Button onClick={hold}>{t("sees.only_simple", { name })}</Button>
        </p>
      )}
      {error && (
        <p className="sv-field-error" role="alert">
          {error}
        </p>
      )}
      {data.free !== "connect" && (
        <ul className="sv-rows sv-people">
          {data.tables.map((table) => (
            <li key={table.table}>
              <span className="sv-col">{table.label}</span>
              <span className="sv-small">{[said(table), table.elsewhere && t("sees.elsewhere")].filter(Boolean).join(" ")}</span>
              {open !== table.table && (
                <button type="button" className="sv-textlink sv-small" aria-label={`${t("sees.change")}: ${table.label}`} onClick={() => setOpen(table.table)}>
                  {t("sees.change")}
                </button>
              )}
              {open === table.table && (
                <Choose
                  username={username}
                  table={table}
                  onClose={() => setOpen(null)}
                  onDone={(now) => {
                    // What that person may see is also said in the list of people.
                    seen.drop(pageKey("settings", locale));
                    setData(() => now);
                    setOpen(null);
                  }}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {!data.free && data.others.length > 0 && <p className="sv-small">{t("sees.others", { names: [...new Set(data.others.map((o) => o.label))].join(", ") })}</p>}
      <ActionBar>
        <ButtonLink href="/simple/settings">{t("sees.back")}</ButtonLink>
      </ActionBar>
    </div>
  );

  function said(table: SeenTable): string {
    const of = whole(locale, table.of);
    if (table.rows === "all") return t("sees.all", { of });
    if (table.rows === "none") return t("sees.none");
    const counted = { sees: whole(locale, table.sees ?? 0), of };
    if (table.rows === "follows") return t("sees.follows", { ...counted, table: table.follows! });
    return t("sees.some", { ...counted, column: table.column_label!, values: table.values!.join(", ") });
  }
}

function Choose({ username, table, onDone, onClose }: { username: string; table: SeenTable; onDone: (now: SeesPage) => void; onClose: () => void }) {
  const { locale, t, why } = useCopy();
  const group = useId();
  const [rows, setRows] = useState<"all" | "some" | "none">(table.rows === "follows" ? "some" : table.rows);
  const [column, setColumn] = useState(table.column ?? "");
  const [values, setValues] = useState<string[]>(table.values ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const { data, failure, reload } = useLoad(() => simple.seesChoices(username, table.table, locale), [username, table.table, locale]);
  const columns = data?.columns ?? [];
  const picked = columns.find((c) => c.name === column);

  const save = async () => {
    if (rows === "some" && (!picked || !values.length)) return setError(t(picked ? "sees.need_value" : "sees.need_column"));
    setBusy(true);
    setError(undefined);
    try {
      onDone(await simple.setSees(username, { table: table.table, rows, ...(rows === "some" ? { column, values } : {}) }, locale));
    } catch (e) {
      setError(why(e));
      setBusy(false);
    }
  };

  return (
    <form
      className="sv-made"
      aria-label={table.label}
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      {table.rows === "follows" && <p className="sv-small">{t("sees.follows_why", { table: table.follows! })}</p>}
      {(["all", "some", "none"] as const).map((id) => (
        <label className="sv-option" key={id}>
          <input type="radio" name={group} checked={rows === id} disabled={busy || (id === "some" && data !== null && !columns.length)} onChange={() => setRows(id)} />
          <span className="sv-option-name">{t(`sees.pick_${id}`)}</span>
          {id === "some" && data !== null && !columns.length && <span className="sv-option-text">{t("sees.no_columns")}</span>}
        </label>
      ))}
      {rows === "some" && !data && <LoadState failure={failure} retry={reload} />}
      {rows === "some" && columns.length > 0 && (
        <>
          <Field
            field={{ name: "column", label: t("sees.column"), type: "select", required: true, options: [...(picked ? [] : [{ id: "", label: t("sees.pick_column") }]), ...columns.map((c) => ({ id: c.name, label: c.label }))] }}
            value={column}
            disabled={busy}
            onChange={(v) => {
              setColumn(v);
              setValues([]);
            }}
          />
          {picked && (
            <fieldset className="sv-sees-values">
              <legend>{t("sees.values", { column: picked.label })}</legend>
              {picked.values.map((v) => (
                <label className="sv-option" key={v.label}>
                  <input
                    type="checkbox"
                    checked={values.includes(v.label)}
                    disabled={busy}
                    onChange={() => setValues((now) => (now.includes(v.label) ? now.filter((x) => x !== v.label) : [...now, v.label]))}
                  />
                  <span className="sv-option-name">
                    {v.label} <span className="sv-small">{t(v.rows === 1 ? "sees.row" : "sees.rows", { n: whole(locale, v.rows) })}</span>
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          <p className="sv-small sv-below">{t("sees.new_values")}</p>
        </>
      )}
      {error && (
        <p className="sv-field-error" role="alert">
          {error}
        </p>
      )}
      <div className="sv-inline sv-usual">
        <Button type="submit" kind="primary" small disabled={busy}>{t("sees.save")}</Button>
        <Button kind="quiet" small disabled={busy} onClick={onClose}>{t("action.cancel")}</Button>
      </div>
    </form>
  );
}

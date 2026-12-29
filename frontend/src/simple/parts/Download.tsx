import { useState } from "react";
import { useCopy } from "../context";
import { fileName, saveFile, tableFile, wholeName } from "../download";
import { moment, whole } from "../format";
import type { Table } from "../types";
import { EXCEL, workbook } from "../workbook";
import Button from "./Button";

interface Props {
  title: string;
  table: Table;
  /** What the file's name says beside the title: for when, and whose. */
  named?: (string | null | undefined)[];
  /** What stands under the title in the file: which time the numbers are of, and where they are from. */
  about?: (string | null | undefined)[];
  /** Loads what is not here yet, and gives all of it. */
  all?: () => Promise<Table>;
}

/** The numbers of a table in a file. */
export default function Download({ title, table, named = [], about = [], all }: Props) {
  const { locale, t, why } = useCopy();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!table.rows.length) return null;
  const file = wholeName(title, ...named);
  const save = async (make: (whole: Table) => void) => {
    setBusy(true);
    setError(null);
    try {
      make(all ? await all() : table);
    } catch (e) {
      setError(why(e));
    } finally {
      setBusy(false);
    }
  };
  const excel = (got: Table) => {
    const lines = [title, ...about, t("file.made", { when: moment(locale, new Date().toISOString()) })].filter((x): x is string => !!x);
    saveFile(fileName(file, "xlsx"), workbook(locale, got, lines), EXCEL);
  };
  return (
    <p className="sv-after-table sv-noprint">
      <Button small disabled={busy} onClick={() => save(excel)}>
        {t("answer.excel")}
      </Button>
      <Button kind="quiet" small disabled={busy} onClick={() => save((got) => saveFile(fileName(file), tableFile(locale, got)))}>
        {t("answer.csv")}
      </Button>
      {table.truncated && !all && <span className="sv-small sv-hint">{t("answer.download_some", { rows: whole(locale, table.rows.length) })}</span>}
      {error && <span role="alert">{error}</span>}
    </p>
  );
}

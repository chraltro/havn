import { useEffect, useId, useState } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../../FocusTrap";
import Waiting from "../../Waiting";
import { useCopy } from "../context";
import { whole } from "../format";
import type { Table } from "../types";
import Button from "./Button";
import DataTable from "./DataTable";
import Download from "./Download";

export interface MarkAt {
  tile: string;
  title: string;
  column: string;
  value: unknown;
  name: string;
  /** The rest of what names a line of a table. */
  also?: { column: string; value: unknown }[];
}

/** The rows one mark of a tile is made of. */
export default function MarkSheet({ at, load, onClose }: { at: MarkAt; load: (at: MarkAt) => Promise<Table>; onClose: () => void }) {
  const { locale, t, why } = useCopy();
  const title = useId();
  const [got, setGot] = useState<Table | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let gone = false;
    load(at).then((table) => !gone && setGot(table), (e) => !gone && setError(why(e)));
    return () => {
      gone = true;
    };
  }, [at]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const root = document.documentElement;
    root.classList.add("sv-locked");
    return () => root.classList.remove("sv-locked");
  }, []);
  const said = t("drill.title", { value: at.name });
  return createPortal(
    <div className="sv sv-shade" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <FocusTrap className="sv-sheet" labelledBy={title} onEscape={onClose} style={undefined} onClick={undefined}>
        <header className="sv-sheet-head">
          <div>
            <h2 id={title}>{said}</h2>
            <p>{at.title}</p>
          </div>
          <Button small onClick={onClose}>
            {t("action.close")}
          </Button>
        </header>
        {error !== null ? (
          <p role="alert">{error}</p>
        ) : !got ? (
          <Waiting label={t("drill.loading")} />
        ) : !got.rows.length ? (
          <p>{t("mark.none")}</p>
        ) : (
          <>
            {got.truncated && <p className="sv-small">{t("mark.first", { count: whole(locale, got.rows.length) })}</p>}
            <DataTable inFull table={got} label={said} />
            <Download title={`${at.title}, ${at.name}`} table={got} />
          </>
        )}
      </FocusTrap>
    </div>,
    document.body,
  );
}

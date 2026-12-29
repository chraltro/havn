import React from "react";

/** The style of a place that holds the name of a file, a model or a table: a long one folds, and is never cut. */
export const FOLDS = { minWidth: 0, whiteSpace: "normal", overflowWrap: "anywhere" };

/** A name that folds after "_", ".", "/" or "-" and not in the middle of a word or before the file ending. */
export default function Name({ children }) {
  const parts = String(children ?? "").split(/(?<=[_/-])(?=.)|(?<=\.)(?=.)(?!\w{1,5}$)/);
  return parts.map((p, i) => <React.Fragment key={i}>{i > 0 && <wbr />}{p}</React.Fragment>);
}

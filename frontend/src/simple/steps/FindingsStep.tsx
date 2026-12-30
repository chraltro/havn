import { useCopy } from "../context";
import Button from "../parts/Button";
import DataTable from "../parts/DataTable";
import Disclosure from "../parts/Disclosure";
import { useStart } from "../pages/useStart";
import type { Table } from "../types";
import StepShell, { type StepProps } from "./StepShell";

interface Finding {
  text: string;
  /** What to ask to get the number as an answer of its own. */
  question: string;
  /** The rows it was written from, or null when the reader may not see them. */
  table: Table | null;
}

/** An answer in words: a list of sentences, each with the numbers behind it and a way to keep them folded under it. */
export default function FindingsStep(p: StepProps) {
  const { t } = useCopy();
  const { start, starting, problem } = useStart(null);
  const items: Finding[] = p.step.props.items;
  return (
    <StepShell {...p} flat asks={{ action: "wrong", back: t("change.back_result") }}>
      <ul className="sv-findings">
        {items.map((f) => (
          <li key={f.text}>
            <p>{f.text}</p>
            {f.table && (
              <Disclosure label={t("findings.numbers")} openLabel={t("findings.numbers_hide")}>
                <DataTable table={f.table} label={f.question} still />
                <Button small disabled={p.sending || starting} onClick={() => start("new_question", { ask: { text: f.question } })}>
                  {t("findings.chart")}
                </Button>
              </Disclosure>
            )}
          </li>
        ))}
      </ul>
      {problem && (
        <p className="sv-line sv-error" role="alert">
          {problem}
        </p>
      )}
      <p className="sv-small sv-dated">{t("findings.may_differ")}</p>
    </StepShell>
  );
}

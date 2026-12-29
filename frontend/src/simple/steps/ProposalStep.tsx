import { simple } from "../api";
import { useCopy } from "../context";
import { navigate } from "../route";
import StepShell, { type StepProps } from "./StepShell";

interface Row {
  name: string;
  before: string;
  after: string;
}

/** What a change does to the figures, before it is used: what is calculated in another way, and some of them before and after. */
export default function ProposalStep(p: StepProps) {
  const { t } = useCopy();
  const { asked, what, rows, more, back } = p.step.props as { asked: string | null; what: string[]; rows: Row[]; more: string | null; back: string | null };
  // The saved answer has a page of its own to go back to. What was built beside it is cleared away.
  const send: StepProps["send"] = (action, read) => {
    if (action !== "keep" || !back) return p.send(action, read);
    simple.cancel(p.session.id).catch(() => null);
    navigate(back);
  };
  return (
    <StepShell {...p} send={send}>
      {asked && <p className="sv-small sv-typed-in">{t("reply.asked", { text: asked })}</p>}
      {what.map((line) => (
        <p key={line}>{line}</p>
      ))}
      <table className="sv-proposal">
        <thead>
          <tr>
            <td />
            <th scope="col">{t("proposal.before")}</th>
            <th scope="col">{t("proposal.after")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name}>
              <th scope="row">{r.name}</th>
              <td>{r.before}</td>
              <td>
                <b>{r.after}</b>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {more && <p className="sv-small sv-hint">{more}</p>}
    </StepShell>
  );
}

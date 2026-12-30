import { useState, type ReactNode } from "react";
import { useEngineerLink } from "../context";
import Asleep from "../parts/Asleep";
import Disclosure from "../parts/Disclosure";
import Mark from "../parts/Mark";
import { brought } from "../brought";
import StepShell, { type StepProps } from "./StepShell";

const TONE = { success: "pass", problem: "fail" } as const;

export default function MessageStep(p: StepProps) {
  const { ShowSomebody } = brought();
  const { tone, text, details, groups, files, show, asleep } = p.step.props;
  const [said, setSaid] = useState<ReactNode>(null);
  const engineer = useEngineerLink();
  const mark = TONE[tone as keyof typeof TONE];
  // One green button at a time: the link is what the page is about once it is made.
  const step = said ? { ...p.step, actions: p.step.actions.map((a) => (a.kind === "primary" ? { ...a, kind: "secondary" as const } : a)) } : p.step;
  return (
    <StepShell {...p} step={step} flat>
      <p className="sv-line sv-message">
        {mark && <Mark tone={mark} />}
        <span>{text}</span>
      </p>
      {asleep && <Asleep />}
      {show && ShowSomebody && (
        <div className="sv-section sv-inline">
          <ShowSomebody kind="answer" about={show.about} title={show.title} disabled={p.sending} quiet say={setSaid} />
          {said && <div className="sv-shown-below">{said}</div>}
        </div>
      )}
      {(groups ?? []).map((g: { title: string; items: string[] }) => (
        <section key={g.title} className="sv-section">
          <h2>{g.title}</h2>
          <ul className="sv-rows">
            {g.items.map((item, i) => (
              <li key={i}>{item}</li>
            ))}
          </ul>
        </section>
      ))}
      {engineer && files && (
        <Disclosure label={files.text}>
          <ul className="sv-rows">
            {files.paths.map((path: string) => (
              <li key={path}>
                <a className="sv-textlink" href={`/build?file=${encodeURIComponent(path)}`}>
                  {path}
                </a>
              </li>
            ))}
          </ul>
        </Disclosure>
      )}
      {details && <p className="sv-details">{details}</p>}
    </StepShell>
  );
}

import Mark from "../parts/Mark";
import StepShell, { type StepProps } from "./StepShell";

const TONE = { success: "pass", problem: "fail" } as const;

export default function MessageStep(p: StepProps) {
  const { tone, text, details, groups } = p.step.props;
  const mark = TONE[tone as keyof typeof TONE];
  return (
    <StepShell {...p} flat>
      <p className="sv-line sv-message">
        {mark && <Mark tone={mark} />}
        <span>{text}</span>
      </p>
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
      {details && <p className="sv-details">{details}</p>}
    </StepShell>
  );
}

import Mark from "../parts/Mark";
import StepShell, { type StepProps } from "./StepShell";

const TONE = { success: "pass", problem: "fail" } as const;

export default function MessageStep(p: StepProps) {
  const { tone, text, details } = p.step.props;
  const mark = TONE[tone as keyof typeof TONE];
  return (
    <StepShell {...p}>
      <p className="sv-line sv-message">
        {mark && <Mark tone={mark} />}
        <span>{text}</span>
      </p>
      {details && <p className="sv-details">{details}</p>}
    </StepShell>
  );
}

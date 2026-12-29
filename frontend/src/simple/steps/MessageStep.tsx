import { useEngineerLink } from "../context";
import Disclosure from "../parts/Disclosure";
import Mark from "../parts/Mark";
import StepShell, { type StepProps } from "./StepShell";

const TONE = { success: "pass", problem: "fail" } as const;

export default function MessageStep(p: StepProps) {
  const { tone, text, details, groups, files } = p.step.props;
  const engineer = useEngineerLink();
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

import { useEffect, useState } from "react";
import { useCopy } from "../context";
import Button from "../parts/Button";
import ActionBar from "../parts/ActionBar";
import Heading from "../parts/Heading";
import Mark from "../parts/Mark";
import type { StepProps } from "./StepShell";

interface Task {
  id: string;
  label: string;
  status: "waiting" | "running" | "done" | "failed";
  detail?: string;
}

const TONE = { waiting: "wait", running: "run", done: "pass", failed: "fail" } as const;
// A task shorter than this needs no count; one longer should show it is alive.
const COUNT_FROM_S = 3;

export default function ProgressStep({ step, sending, cancel, note }: StepProps) {
  const { t } = useCopy();
  const tasks: Task[] = step.props.tasks;
  const running = tasks.find((x) => x.status === "running");
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    setSeconds(0);
    if (!running) return;
    const began = Date.now();
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - began) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [running?.id]);

  return (
    <div className="sv-page">
      <div className="sv-titlerow">
        <Heading name={step.title} />
        {step.progress && <span>{t("step.of", step.progress)}</span>}
      </div>
      {step.body && <p className="sv-lead">{step.body}</p>}
      <ul className="sv-panel sv-rows sv-tasks">
        {tasks.map((x) => (
          <li key={x.id} data-status={x.status}>
            <Mark tone={TONE[x.status]} />
            <span>{x.label}</span>
            <span className="sv-task-word">
              {x === running && seconds >= COUNT_FROM_S ? t("task.running_for", { seconds }) : t(`task.${x.status}`)}
            </span>
            {x.detail && <span className="sv-small">{x.detail}</span>}
          </li>
        ))}
      </ul>
      <p className="sv-sr" role="status">
        {running?.label}
      </p>
      <ActionBar note={note}>
        <Button kind="quiet" disabled={sending} onClick={cancel}>
          {t("action.cancel")}
        </Button>
      </ActionBar>
    </div>
  );
}

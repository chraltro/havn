import { useEffect, useState } from "react";
import { useCopy } from "../context";
import Button from "../parts/Button";
import ActionBar from "../parts/ActionBar";
import Heading from "../parts/Heading";
import Mark from "../parts/Mark";
import type { StepProps } from "./StepShell";
import { roughly } from "../format";

interface Task {
  id: string;
  label: string;
  status: "waiting" | "running" | "done" | "failed";
  detail?: string;
}

/**
 * The task that is being worked on. Between two tasks the server reads what the
 * next one needs, and says that it runs first when it has. A task with a detail
 * says itself what it waits for, and after one that failed something else may come.
 */
export function current(tasks: Task[]): Task | undefined {
  const running = tasks.find((x) => x.status === "running");
  if (running) return running;
  const next = tasks.findIndex((x) => x.status === "waiting");
  if (next < 0 || tasks[next].detail || (next > 0 && tasks[next - 1].status !== "done")) return undefined;
  return { ...tasks[next], status: "running" };
}

const TONE = { waiting: "wait", running: "run", done: "pass", failed: "fail" } as const;
// A task shorter than this needs no count; one longer should show it is alive.
const COUNT_FROM_S = 3;
// What is over by then needs no word on how long it takes.
const SHORT_S = 10;
// After this the first question of all is no longer an ordinary one.
const FIRST_S = 120;

export default function ProgressStep({ step, session, sending, offline, cancel, note, tell }: StepProps) {
  const { locale, t } = useCopy();
  const running = current(step.props.tasks);
  const tasks: Task[] = step.props.tasks.map((x: Task) => (x.id === running?.id ? running : x));
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    setSeconds(0);
    if (!running || offline) return;
    const began = Date.now();
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - began) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [running?.id, offline]);

  // Counted from when the page was opened, or the job before this one ended: somebody who comes back has waited longer, and knows it.
  const [waited, setWaited] = useState(0);
  useEffect(() => {
    setWaited(0);
    const began = Date.now();
    const timer = setInterval(() => setWaited((Date.now() - began) / 1000), 5000);
    return () => clearInterval(timer);
  }, [step.id]);
  const usual: number | null = step.props.usual_s ?? null;
  // A question to the language model takes about this long until the workspace has times of its own.
  const question = session.kind === "new_question";

  return (
    <div className="sv-page">
      <Heading name={step.title} />
      {(step.body || session.asked) && <p className="sv-lead sv-asked">{step.body || session.asked}</p>}
      <ul className="sv-panel sv-rows sv-tasks">
        {tasks.map((x) => (
          <li key={x.id} data-status={x.status}>
            <Mark tone={TONE[x.status]} />
            <span>{x.label}</span>
            <span className="sv-task-word">
              {x === running && offline
                ? t("task.no_network")
                : x === running && seconds >= COUNT_FROM_S
                  ? t("task.running_for", { seconds })
                  : t(`task.${x.status}`)}
            </span>
            {x.detail && <span className="sv-small">{x.detail}</span>}
          </li>
        ))}
      </ul>
      {!offline && (usual === null ? question || waited >= 5 : usual >= SHORT_S) && (
        <p className="sv-small sv-usual">
          {t(usual === null ? (question && waited < FIRST_S ? "wait.first" : "wait.unknown") : waited > usual * 2 ? "wait.longer" : "wait.usual", { time: usual === null ? "" : roughly(locale, usual) })}
        </p>
      )}
      {tell && (
        <div className="sv-tell" role="status">
          <span>{t("tell.ask")}</span>
          <span className="sv-actions">
            <Button small onClick={tell.yes}>
              {t("tell.yes")}
            </Button>
            <Button small kind="quiet" onClick={tell.no}>
              {t("tell.no")}
            </Button>
          </span>
        </div>
      )}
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

import { clockText } from "./timeAgo";

const WORDS = {
  manual: "By hand", ui: "By hand", pipeline: "By hand", scheduled: "Schedule", schedule: "Schedule",
  catchup: "Schedule, caught up", "command line": "Command line", "file change": "A changed file",
  "language model": "By the language model",
};

/** What started a run, and who: "By hand, eli", "Schedule", "After nightly". Empty for a run from before this was kept. */
export function startedText(run) {
  const how = run?.trigger;
  if (!how) return run?.started_by || "";
  const word = WORDS[how] || how.charAt(0).toUpperCase() + how.slice(1);
  if (how === "language model" && run.started_by) return `${word}, asked by ${run.started_by}`;
  return run.started_by && run.started_by !== how ? `${word}, ${run.started_by}` : word;
}

/** How a run is called: its job or stream, else its one target, else how many steps it had. */
export function runName(run) {
  if (run.name) return run.name;
  if (run.model_count === 1 && run.target) return run.target;
  return `${run.model_count} step${run.model_count === 1 ? "" : "s"}`;
}

/** "planned 06:00, 22 s late" when a run had a planned time. */
export function plannedText(run) {
  if (!run?.planned_for || !run.started_at) return "";
  const late = Math.round((new Date(run.started_at) - new Date(run.planned_for)) / 1000);
  const [day, time] = clockText(run.planned_for).split(" ");
  const when = day === clockText(run.started_at).split(" ")[0] ? time : `${day} ${time}`;
  return late < 1 ? `planned ${when}` : `planned ${when}, ${spanText(late)} late`;
}

/** Seconds as one or two units: "22 s", "4 min", "2 h 5 min". */
function spanText(seconds) {
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const rest = minutes % 60;
  return `${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ""}`;
}

/** A clock that runs: "0:07", "1:32", "1:02:07". */
export function clockOf(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  const two = (n) => String(n).padStart(2, "0");
  const h = Math.floor(s / 3600);
  return h ? `${h}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}` : `${Math.floor(s / 60)}:${two(s % 60)}`;
}

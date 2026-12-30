import { $f, $t } from "./words";
import { many } from "./plural";
import React, { createContext, useContext, useState, useCallback, useRef, useEffect } from "react";
import { api, type OutputEntry, type RunFailure, type RunSummary } from "./api";
import { isPutAway, stillFailing } from "./runCard";
import { mayBuildHere } from "./sharedBuild";

interface PipelineState {
  running: boolean;
  output: OutputEntry[];
  runSummary: RunSummary | null;
  progress: number;
  addOutput: (type: OutputEntry["type"], message: string) => void;
  clearOutput: () => void;
  setRunSummary: (summary: RunSummary | null) => void;
  runTransformAll: (force?: boolean) => Promise<void>;
  runStream: (name: string, force?: boolean) => Promise<void>;
  cancelPipeline: () => Promise<void>;
  runLint: (fix?: boolean) => Promise<void>;
  runCurrentScript: (scriptPath: string) => Promise<void>;
  runSingleModel: (modelName: string) => Promise<void>;
  /** Run a graph selector (`+gold.orders`, `tag:daily`, ...) as one target. */
  runSelection: (selector: string) => Promise<void>;
  runContracts: () => Promise<void>;
  runPipeline: (steps?: string[], force?: boolean) => Promise<void>;
}

const PipelineContext = createContext<PipelineState | null>(null);

interface PipelineProviderProps {
  children: React.ReactNode;
  onTablesChanged: () => void;
  onPipelineComplete?: () => void;
}

/** "9 checks passed", "2 of 9 checks failed". */
export function checksInWords({ passed, failed }: { passed: number; failed: number }): string {
  const n = passed + failed;
  const word = n === 1 ? "check" : "checks";
  return failed ? `${failed} of ${n} ${word} failed` : `${n} ${word} passed`;
}

interface EventProcessor {
  (event: string, data: Record<string, unknown>): void;
  gotComplete: () => boolean;
}

/**
 * Process SSE events from the pipeline event stream.
 * Shared between runStream and reconnect-on-mount.
 */
export function createEventProcessor(
  addOutput: (type: OutputEntry["type"], message: string, serverTs?: number) => void,
  setProgress: React.Dispatch<React.SetStateAction<number>>,
  setRunning: React.Dispatch<React.SetStateAction<boolean>>,
  setRunSummary: React.Dispatch<React.SetStateAction<RunSummary | null>>,
  onTablesChanged: () => void,
  onPipelineComplete?: () => void,
  firstLineMsgRef?: React.MutableRefObject<string>,
  resolve?: () => void,
) {
  const models: { name: string; result: string }[] = [];
  const failures: RunFailure[] = [];
  let totalRows = 0;
  const checks = { passed: 0, failed: 0 };
  let hasError = false;
  let totalItems = 0;
  let completedItems = 0;
  let gotComplete = false;
  const nodeStartTimes: Record<string, number> = {};

  let pipelineRunId: string | null = null;
  // The last line a traceback names in each file, so the card can open the script where it failed.
  const tracebackLines: Record<string, number> = {};

  const processor = (event: string, data: Record<string, unknown>) => {
    const serverTs = data.ts as number | undefined;
    switch (event) {
      case "start": {
        totalItems = (data.total as number) || 0;
        const opLabel = data.label as string || data.stream as string || "Running";
        if (data.pipeline_run_id) pipelineRunId = data.pipeline_run_id as string;
        addOutput("info", `${opLabel}...`, serverTs);
        if (firstLineMsgRef) firstLineMsgRef.current = `${opLabel}...`;
        break;
      }
      case "step_start":
        break;
      case "model_start": {
        const action = data.action as string;
        const mName = data.name as string;
        const num = data.num as number || 0;
        const verb = action === "ingest" ? "Ingesting" : action === "export" ? "Exporting" : "Building";
        const prefix = totalItems && num ? `(${num}/${totalItems}) ` : "";
        nodeStartTimes[mName] = Date.now();
        const displayName = (action === "ingest" || action === "export") && !mName.includes("/") ? `${action}/${mName}` : mName;
        addOutput("log", `${prefix}${verb} ${displayName}...`, serverTs);
        break;
      }
      case "model_end": {
        completedItems++;
        if (totalItems > 0) setProgress(completedItems / totalItems);
        const status = data.status as string;
        const mName = data.name as string;
        const action = data.action as string;
        const dur = data.duration_ms as number | undefined;
        const rows = data.row_count as number | undefined;
        const rowsAff = data.rows_affected as number | undefined;
        const err = data.error as string | undefined;
        const num = data.num as number || 0;

        const prefix = totalItems && num ? `(${num}/${totalItems}) ` : "";
        let msg = "";
        // Prefer server-reported duration: it measures the actual model run.
        // wallMs measures from start-event arrival to end-event arrival, which
        // can be near-zero when SSE events are batched in the same frame and
        // misleadingly under-reports. Fall back to wallMs only if server didn't
        // send one.
        const wallMs = nodeStartTimes[mName] ? Date.now() - nodeStartTimes[mName] : 0;
        const durVal = (typeof dur === "number" && dur > 0) ? dur : wallMs;
        // Show ms when sub-second (so a 6.1s job never reads as "0.0s"); two
        // decimals between 1-10s; one decimal above. Skip entirely when 0.
        let durStr = "";
        if (durVal > 0) {
          if (durVal < 1000) durStr = `(${Math.round(durVal)}ms)`;
          else if (durVal < 10000) durStr = `(${(durVal / 1000).toFixed(2)}s)`;
          else durStr = `(${(durVal / 1000).toFixed(1)}s)`;
        }
        const verb = action === "ingest" ? "Ingested" : action === "export" ? "Exported" : "Built";
        const rowCount = rows || rowsAff || 0;
        const rowStr = rowCount ? many(rowCount, "row") : "";
        const held = data.checks as { passed: number; failed: number } | null | undefined;
        if (held) { checks.passed += held.passed; checks.failed += held.failed; }
        const details = [rowStr, durStr].filter(Boolean).join(" ") + (held ? `, ${checksInWords(held)}` : "");
        const displayName = (action === "ingest" || action === "export") && !mName.includes("/") ? `${action}/${mName}` : mName;

        // A skip that carries a reason was held back, not unchanged: its
        // source is stale, or something upstream of it failed in this run.
        // "skipped_upstream_blocked" is the older spelling of the same thing.
        const isSkip = status === "skipped" || status === "skipped_upstream_blocked";
        const heldBack = isSkip && (!!err || status === "skipped_upstream_blocked");
        if (heldBack) {
          msg = `${prefix}Skipped ${displayName}: ${err || "upstream blocked"}`;
        } else if (isSkip) {
          msg = `${prefix}Skipped ${displayName} (no changes)`;
        } else if (status === "inlined") {
          // Ephemeral: never materialized, carried into consumers as a CTE.
          msg = `${prefix}Inlined ${displayName} (ephemeral)`;
        } else if (status === "error" || status === "assertion_failed") {
          const cleanErr = err?.replace(/[\x00]/g, ".").replace(/\.+/g, ".") || "";
          msg = `${prefix}Failed ${displayName}${cleanErr ? `: ${cleanErr}` : ""}`;
        } else {
          msg = `${prefix}${verb} ${displayName}${details ? `: ${details}` : ""}`;
        }

        if (rowCount) totalRows += rowCount;
        const level = status === "error" || status === "assertion_failed" ? "error"
          : heldBack ? "warn"
          : isSkip || status === "inlined" ? "log"
          : "success";
        addOutput(level as OutputEntry["type"], msg, serverTs);

        if (!isSkip) {
          models.push({ name: mName, result: status });
        }
        if (status === "error" || status === "assertion_failed") {
          hasError = true;
          const script = action === "ingest" || action === "export";
          const at = /^LINE (\d+): /m.exec(err || "");
          failures.push({
            name: displayName,
            error: (err || "").replace(/[\x00]/g, ".").replace(/\.+/g, ".") || (status === "assertion_failed" ? "an assertion failed" : "failed"),
            ...(script ? { file: displayName } : {}),
            ...(at && !script ? { line: Number(at[1]) } : {}),
          });
        }
        break;
      }
      case "validation": {
        // What the check before a build found. An error here stops the run before anything is built.
        const model = (data.model as string) || "";
        const message = (data.message as string) || "";
        const line = data.line as number | undefined;
        const failed = data.severity === "error";
        const where = model ? `${model}${line != null ? `:${line}` : ""}: ` : "";
        addOutput(failed ? "error" : "warn", `${where}${message}`, serverTs);
        if (failed) {
          hasError = true;
          failures.push({ name: model, error: message, ...(line != null ? { line } : {}) });
        }
        break;
      }
      case "lint_violation": {
        const file = data.file as string;
        const line = data.line as number;
        const col = data.col as number;
        const code = data.code as string;
        const desc = data.description as string;
        const fixable = data.fixable as boolean;
        const tag = fixable === false ? " (unfixable)" : "";
        addOutput("warn", `${file}:${line}:${col} [${code}] ${desc}${tag}`, serverTs);
        break;
      }
      case "contract_result": {
        const cr = data as Record<string, unknown>;
        const contractName = cr.contract_name as string;
        const model = cr.model as string;
        const passed = cr.passed as boolean;
        const assertions = (cr.assertions || []) as { expression: string; passed: boolean; detail: string }[];
        const ruleCount = assertions.length;
        const failedCount = assertions.filter(a => !a.passed).length;
        const durMs = cr.duration_ms as number;
        const crError = cr.error as string | undefined;

        if (crError && ruleCount === 0) {
          addOutput("warn", `SKIP  ${contractName} on ${model}: ${crError}`, serverTs);
        } else if (passed) {
          addOutput("info", `PASS  ${contractName} on ${model} -- ${ruleCount} rule${ruleCount !== 1 ? "s" : ""} passed [${durMs}ms]`, serverTs);
        } else {
          addOutput("error", `FAIL  ${contractName} on ${model} -- ${failedCount} of ${ruleCount} rule${ruleCount !== 1 ? "s" : ""} failed [${durMs}ms]`, serverTs);
          for (const a of assertions) {
            if (!a.passed) {
              addOutput("error", `       ${a.expression}  -->  ${a.detail || "failed"}`, serverTs);
            }
          }
          if (crError) addOutput("error", `       Error: ${crError}`, serverTs);
        }
        if (!passed) {
          hasError = true;
          failures.push({
            name: contractName,
            error: assertions.filter((a) => !a.passed).map((a) => `${a.expression}: ${a.detail || "failed"}`).join("; ") || crError || "failed",
          });
        }
        break;
      }
      case "script_output": {
        const line = data.line as string;
        const at = /^\s*File "([^"]+)", line (\d+)/.exec(line);
        if (at) tracebackLines[at[1]] = Number(at[2]);
        addOutput("log", line, serverTs);
        break;
      }
      case "complete": {
        gotComplete = true;
        const durS = (data.duration_seconds as number) || 0;
        const pipelineStatus = data.status as string;
        const op = (data.operation as string) || "stream";
        const isCancelled = pipelineStatus === "cancelled";
        // Each part of havn has its own word for a failure ("failed", "error", "failure", "timeout"),
        // so only what is known to have gone well is taken as that. A skip with a reason did not run.
        const skipped = pipelineStatus === "skipped";
        if (!isCancelled && pipelineStatus !== "success" && !(skipped && !data.error)) hasError = true;
        const level = isCancelled ? "warn" : hasError ? "error" : "info";

        // Operation-specific completion messages
        if (op === "lint") {
          const lintErr = data.error as string | undefined;
          if (lintErr) {
            addOutput("error", lintErr, serverTs);
          } else {
            const count = data.count as number || 0;
            const fixed = data.fixed as number || 0;
            const isFix = data.fix as boolean;
            if (isFix) {
              const parts: string[] = [];
              if (fixed > 0) parts.push(`${fixed} fixed`);
              if (count > 0) parts.push(`${many(count, "violation")} remain (unfixable by SQLFluff)`);
              addOutput("info", parts.length > 0 ? parts.join(", ") + "." : "All fixable violations resolved.", serverTs);
            } else {
              addOutput("info", count === 0 ? "No lint violations found." : `${many(count, "violation")} found.`, serverTs);
            }
          }
          addOutput(level as OutputEntry["type"], `Lint completed in ${durS}s`, serverTs);
        } else if (op === "contracts") {
          const contractErr = data.error as string | undefined;
          if (contractErr) {
            addOutput("error", contractErr, serverTs);
          } else {
            const total = data.total as number || 0;
            const passed = data.passed as number || 0;
            const failed = data.failed as number || 0;
            if (total === 0) {
              addOutput("warn", "No contracts found. Create YAML files in contracts/ to get started.", serverTs);
            } else if (failed === 0) {
              addOutput("info", `Done: ${passed} contract${passed !== 1 ? "s" : ""} passed`, serverTs);
            } else {
              addOutput("error", `Done: ${failed} contract${failed !== 1 ? "s" : ""} failed, ${passed} passed`, serverTs);
            }
          }
          addOutput(level as OutputEntry["type"], `Contracts completed in ${durS}s`, serverTs);
        } else if (op === "script") {
          const scriptPath = data.script_path as string || "";
          const scriptErr = data.error as string;
          const rowsAff = data.rows_affected as number || 0;
          if (scriptErr) {
            addOutput("error", scriptErr, serverTs);
            const line = tracebackLines[scriptPath];
            failures.push({ name: scriptPath, error: scriptErr, file: scriptPath, ...(line ? { line } : {}) });
          }
          const details = [rowsAff ? many(rowsAff, "row") : "", `${durS}s`].filter(Boolean).join(", ");
          const verb = isCancelled ? "Cancelled" : hasError ? "Failed" : skipped ? "Skipped"
            : scriptPath.includes("ingest") ? "Ingested" : scriptPath.includes("export") ? "Exported" : "Ran";
          const name = scriptPath.split("/").pop() || scriptPath;
          addOutput(level as OutputEntry["type"], `${verb} ${name}: ${details}`, serverTs);
        } else {
          const genericErr = data.error as string | undefined;
          if (genericErr) {
            addOutput("error", genericErr, serverTs);
            failures.push({ name: "", error: genericErr });
          }
          const opLabel = op === "transform" ? $t("Transform") : $t("Pipeline");
          addOutput(level as OutputEntry["type"], isCancelled ? $f("{0} {1} after {2}s", [opLabel, $t(pipelineStatus), durS]) : $f("{0} {1} in {2}s", [opLabel, $t(pipelineStatus), durS]), serverTs);
        }

        setProgress(1);
        if (firstLineMsgRef) firstLineMsgRef.current = "";
        if (op === "transform" || op === "stream") onTablesChanged();

        const summaryType = (op === "stream" || op === "transform" || op === "lint" || op === "script" || op === "contracts") ? op : "stream";
        // Capture pipeline_run_id from complete event if not already set
        if (data.pipeline_run_id) pipelineRunId = data.pipeline_run_id as string;
        const summary: RunSummary = {
          type: summaryType as RunSummary["type"],
          status: isCancelled || hasError ? "failed" : "success",
          models,
          totalRows,
          ...(checks.passed + checks.failed ? { checks } : {}),
          duration: Math.round(durS * 1000),
          errors: new Set(failures.map((f) => f.name)).size,
          failures,
          pipelineRunId: pipelineRunId || null,
          ...(serverTs ? { key: `${op}@${serverTs}` } : {}),
        };
        setRunSummary(summary);
        if (!hasError && !isCancelled) onPipelineComplete?.();
        setRunning(false);
        resolve?.();
        break;
      }
      case "error": {
        const errMsg = data.message as string;
        if (firstLineMsgRef) firstLineMsgRef.current = "";
        if (errMsg && (errMsg.includes("network error") || errMsg.includes("Failed to fetch") || errMsg.includes("AbortError"))) {
          addOutput("warn", "Connection to server lost. The server may have been restarted.");
        } else {
          addOutput("error", errMsg || "An unknown error occurred");
        }
        setRunning(false);
        resolve?.();
        break;
      }
    }
  };

  // Expose gotComplete flag for post-stream checking
  (processor as EventProcessor).gotComplete = () => gotComplete;
  return processor as EventProcessor;
}

export function PipelineProvider({ children, onTablesChanged, onPipelineComplete }: PipelineProviderProps) {
  const [running, setRunning] = useState(false);
  const [output, setOutput] = useState<OutputEntry[]>(() => {
    try {
      const saved = sessionStorage.getItem('havn_pipeline_output');
      return saved ? JSON.parse(saved) : [];
    } catch { return []; }
  });
  const [runSummary, setRunSummary] = useState<RunSummary | null>(() => {
    try {
      // A reload brings back a failure, which stays until dismissed. A
      // success was already seen, and its card would cover the page again.
      const saved = sessionStorage.getItem('havn_run_summary');
      const summary = saved ? JSON.parse(saved) : null;
      return summary && summary.status !== "success" && !isPutAway(summary) ? summary : null;
    } catch { return null; }
  });
  const [progress, setProgress] = useState(0);

  const elapsedRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const startTimeRef = useRef<number>(0);
  const firstLineMsgRef = useRef<string>("");

  // Persist output to sessionStorage
  const outputRef = useRef(output);
  outputRef.current = output;
  const runSummaryRef = useRef(runSummary);
  runSummaryRef.current = runSummary;

  useEffect(() => {
    const timer = setTimeout(() => {
      try {
        const toSave = output.length > 500 ? output.slice(-500) : output;
        sessionStorage.setItem('havn_pipeline_output', JSON.stringify(toSave));
      } catch { /* storage full - ignore */ }
    }, 300);
    return () => clearTimeout(timer);
  }, [output]);

  // Persist runSummary to sessionStorage
  useEffect(() => {
    try {
      if (runSummary) sessionStorage.setItem('havn_run_summary', JSON.stringify(runSummary));
      else sessionStorage.removeItem('havn_run_summary');
    } catch { /* ignore */ }
  }, [runSummary]);

  // Force-persist on page unload (useEffect may not fire before unload)
  useEffect(() => {
    const handler = () => {
      try {
        const toSave = outputRef.current.length > 500 ? outputRef.current.slice(-500) : outputRef.current;
        sessionStorage.setItem('havn_pipeline_output', JSON.stringify(toSave));
        if (runSummaryRef.current) sessionStorage.setItem('havn_run_summary', JSON.stringify(runSummaryRef.current));
      } catch { /* ignore */ }
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, []);

  // Clear output if server has restarted (boot time changed)
  const bootCheckDone = useRef(false);
  useEffect(() => {
    if (bootCheckDone.current) return;
    bootCheckDone.current = true;
    fetch("/api/health").then(r => r.json()).then(d => {
      const currentBoot = String(d.boot || "");
      const lastBoot = sessionStorage.getItem("havn_server_boot");
      if (currentBoot) sessionStorage.setItem("havn_server_boot", currentBoot);
      if (lastBoot && lastBoot !== currentBoot) {
        // Server restarted — clear all persisted output
        setOutput([]);
        setRunSummary(null);
        sessionStorage.removeItem("havn_pipeline_output");
        sessionStorage.removeItem("havn_run_summary");
      }
    }).catch(() => {});
  }, []);

  // Reconnect to active operation on mount (handles page refresh)
  const reconnectAttempted = useRef(false);
  useEffect(() => {
    if (reconnectAttempted.current) return;
    reconnectAttempted.current = true;

    api.getActiveStream().then((data) => {
      // If no operation is running or has finished with events, nothing to do
      if (!data.running && !(data.finished && data.total_events > 0)) return;

      // If operation already finished and we have saved output, keep it
      if (!data.running && data.finished && output.length > 0) return;

      if (data.running) {
        setRunning(true);
      }
      setRunSummary(null);

      // Clear existing output -- the fresh replay from the server replaces it
      setOutput([]);
      sessionStorage.removeItem('havn_pipeline_output');
      sessionStorage.removeItem('havn_run_summary');

      // A run that ended before this page opened leaves its output, and its card only if it failed:
      // the card for a run that went well is news once, not at every visit after it. Nor is a failure
      // that was put away, or put right since.
      const overBefore = !data.running;
      const keepFailure: typeof setRunSummary = (next) => {
        if (typeof next === "function" || !next || next.status === "success" || isPutAway(next)) return;
        api.getHome().then((home) => {
          if (stillFailing(next, home.failing).length) setRunSummary((shown) => shown ?? { ...next, seen: true });
        }).catch(() => {});
      };

      // No "Reconnecting" message -- seamless replay
      const processor = createEventProcessor(
        addOutput,
        setProgress,
        setRunning,
        overBefore ? keepFailure : setRunSummary,
        onTablesChanged,
        overBefore ? undefined : onPipelineComplete,
      );

      // Connect from event 0 -- replay the entire buffer
      const { done } = api.connectToStreamEvents(0, processor);

      // After SSE stream ends, check if we got the complete event.
      // If not, the pipeline may have finished while we were disconnected.
      done.then(() => {
        if (!processor.gotComplete()) {
          api.getActiveStream().then((active) => {
            if (active.finished && !active.running) {
              // Pipeline finished but we missed the complete event — synthesize it
              const durS = active.duration_seconds ?? 0;
              const status = active.status ?? "failed";
              processor("complete", {
                operation: active.operation ?? "stream",
                stream: active.stream_name,
                status,
                duration_seconds: durS,
                ts: Date.now() / 1000,
              });
            }
          }).catch(() => { /* ignore */ });
        }
      });
    }).catch(() => {
      // Server not reachable or auth issue -- ignore
    });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Elapsed timer: update the first output line every second while running
  useEffect(() => {
    if (running && firstLineMsgRef.current) {
      startTimeRef.current = Date.now();
      elapsedRef.current = setInterval(() => {
        const elapsed = Math.floor((Date.now() - startTimeRef.current) / 1000);
        setOutput((prev) => {
          if (prev.length === 0) return prev;
          const first = prev[0];
          const updated = { ...first, message: `${firstLineMsgRef.current} ${elapsed}s` };
          return [updated, ...prev.slice(1)];
        });
      }, 1000);
    }
    return () => {
      if (elapsedRef.current) {
        clearInterval(elapsedRef.current);
        elapsedRef.current = null;
      }
    };
  }, [running]);

  const addOutput = useCallback((type: OutputEntry["type"], message: string, serverTs?: number) => {
    const ts = serverTs
      ? new Date(serverTs * 1000).toLocaleTimeString()
      : new Date().toLocaleTimeString();
    setOutput((prev) => [...prev, { type, message, ts }]);
  }, []);

  const clearOutput = useCallback(() => {
    setOutput([]);
    sessionStorage.removeItem('havn_pipeline_output');
    sessionStorage.removeItem('havn_run_summary');
  }, []);

  // Shared helper: start a background operation and connect to SSE
  const startAndConnect = useCallback((
    startFn: () => Promise<{ status: string }>,
    _label: string,
    asked?: string,
  ): Promise<void> => {
    setRunning(true);
    setRunSummary(null);
    setProgress(0);
    // Clear any stale "Pipeline complete" hint left from the previous run
    // so the new run isn't accompanied by an outdated success notification.
    try {
      const evt = new CustomEvent('havn_dismiss_completion_hints');
      window.dispatchEvent(evt);
    } catch {}

    return new Promise<void>(async (resolve) => {
      try {
        const startResult = await startFn();
        if (startResult.status === "already_running") {
          // The server says what holds it: a UI run, or a scheduled one.
          const msg = (startResult as { message?: string }).message;
          addOutput("warn", msg || "An operation is already running.");
          setRunning(false);
          resolve();
          return;
        }

        const processor = createEventProcessor(
          addOutput, setProgress, setRunning,
          (next) => setRunSummary(asked && next && typeof next !== "function" ? { ...next, asked } : next),
          onTablesChanged, onPipelineComplete, firstLineMsgRef, resolve,
        );

        const { done } = api.connectToStreamEvents(0, processor);
        done.then(() => {
          if (!processor.gotComplete()) {
            api.getActiveStream().then((active) => {
              if (active.finished && !active.running) {
                processor("complete", {
                  operation: active.operation ?? "stream",
                  stream: active.stream_name,
                  status: active.status ?? "failed",
                  duration_seconds: active.duration_seconds ?? 0,
                  ts: Date.now() / 1000,
                });
              }
            }).catch(() => { setRunning(false); resolve(); });
          }
        });
      } catch (e: unknown) {
        addOutput("error", (e as Error).message);
        firstLineMsgRef.current = "";
        setRunning(false);
        resolve();
      }
    });
  }, [addOutput, onTablesChanged, onPipelineComplete]);

  // The same for what writes to the tables: on a branch it asks first (sharedBuild.js).
  const buildAndConnect = useCallback(async (startFn: () => Promise<{ status: string }>, label: string, asked?: string): Promise<void> => {
    if (await mayBuildHere()) await startAndConnect(startFn, label, asked);
  }, [startAndConnect]);

  const runTransformAll = useCallback((force: boolean = false) =>
    buildAndConnect(
      () => api.startTransform(null, force),
      `Running transform${force ? " (force)" : ""}...`,
    ),
  [buildAndConnect]);

  const runStream = useCallback((name: string, force: boolean = false) =>
    buildAndConnect(
      () => api.startStream(name, force),
      `Running pipeline ${name}${force ? " (full refresh)" : ""}...`,
    ),
  [buildAndConnect]);

  const cancelPipeline = useCallback(async () => {
    try {
      await api.cancelStream();
      addOutput("warn", "Cancellation requested...");
    } catch (e: unknown) {
      addOutput("error", (e as Error).message);
    }
  }, [addOutput]);

  const runLint = useCallback((fix: boolean = false) =>
    startAndConnect(
      () => api.startLint(fix),
      fix ? "Running SQLFluff lint --fix..." : "Running SQLFluff lint...",
    ),
  [startAndConnect]);

  const runCurrentScript = useCallback((scriptPath: string) =>
    buildAndConnect(
      () => api.startScript(scriptPath),
      `Running script ${scriptPath}...`,
    ),
  [buildAndConnect]);

  const runSingleModel = useCallback((modelName: string) =>
    buildAndConnect(
      () => api.startTransform([modelName], true),
      `Running transform for ${modelName}...`,
      modelName,
    ),
  [buildAndConnect]);

  // A selector goes through as a single target: the server resolves it with
  // the same code `havn transform <selector>` uses. No --force, because a
  // selector already says what to rebuild.
  const runSelection = useCallback((selector: string) =>
    buildAndConnect(
      () => api.startTransform([selector], false),
      `Running transform for ${selector}...`,
      selector,
    ),
  [buildAndConnect]);

  const runContracts = useCallback(() =>
    startAndConnect(
      () => api.startContracts(),
      "Running data contracts...",
    ),
  [startAndConnect]);

  const runPipeline = useCallback((steps: string[] = ["ingest", "transform", "export"], force: boolean = false) =>
    buildAndConnect(
      () => api.startPipeline(steps, force),
      `Running ${steps.join(" + ")}${force ? " (force)" : ""}...`,
    ),
  [buildAndConnect]);

  return (
    <PipelineContext.Provider
      value={{
        running: !!running,
        output,
        runSummary,
        progress,
        addOutput,
        clearOutput,
        setRunSummary,
        runTransformAll,
        runStream,
        cancelPipeline,
        runLint,
        runCurrentScript,
        runSingleModel,
        runSelection,
        runContracts,
        runPipeline,
      }}
    >
      {children}
    </PipelineContext.Provider>
  );
}

export function usePipeline(): PipelineState {
  const ctx = useContext(PipelineContext);
  if (!ctx) throw new Error("usePipeline must be used within PipelineProvider");
  return ctx;
}

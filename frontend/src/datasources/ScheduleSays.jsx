import React, { useEffect, useState } from "react";
import { api } from "../api";
import { describeCron, isValidSchedule, scheduleProblem } from "../orchestration/cron";
import { st } from "./styles";

/** What a connector's schedule will do, before it is saved: when, what is loaded, and which models are built after it. */
export function ScheduleSays({ schedule, schema, tables }) {
  const [builds, setBuilds] = useState(null);
  const [zone, setZone] = useState("");
  useEffect(() => { api.getScheduler?.().then((r) => setZone(r?.timezone || "")).catch(() => {}); }, []);
  const wanted = tables.map((t) => `source:${schema}.${t}+`).join("|");

  useEffect(() => {
    let alive = true;
    setBuilds(null);
    if (!wanted) return undefined;
    Promise.all(wanted.split("|").map((s) => api.listModels(s)))
      .then((found) => { if (alive) setBuilds([...new Set(found.flat().map((m) => `${m.schema}.${m.name}`))]); })
      .catch(() => { /* the sentence without names still holds */ });
    return () => { alive = false; };
  }, [wanted]);

  const when = !schedule?.trim() ? "Only when you run it"
    : isValidSchedule(schedule) ? describeCron(schedule) : scheduleProblem(schedule);
  return (
    <div style={{ ...st.summaryRow, gap: 24 }}>
      <span style={st.summaryLabel}>Schedule</span>
      <span style={{ textAlign: "right" }}>
        {when}{schedule?.trim() && <span style={st.mono}> ({schedule})</span>}{schedule?.trim() && zone && isValidSchedule(schedule) && `, ${zone}`}.
        {" "}It loads {tables.length ? tables.map((t) => `${schema}.${t}`).join(", ") : "the tables it finds"}, then builds
        {" "}the models that read {tables.length === 1 ? "it" : "them"}, and what is built from those
        {builds === null ? "." : builds.length ? `: ${builds.join(", ")}.` : ". There are none yet."}
      </span>
    </div>
  );
}

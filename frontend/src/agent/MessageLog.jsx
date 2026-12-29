import React, { useState } from "react";
import ChangeSetCard from "../ChangeSetCard";
import { btn } from "../buttonStyle";
import { AGENTS } from "./agents";
import { st } from "./styles";
import { ToolEntry } from "./ToolEntry";
import { renderMarkdown } from "./markdown";

// A prompt of more than this many lines is folded: what matters in the log is the answer.
const LINES = 8;

/** What was sent, with the line breaks it had. */
function Sent({ text }) {
  const [open, setOpen] = useState(false);
  const lines = String(text || "").split("\n");
  const long = lines.length > LINES;
  return (
    <>
      <div style={st.userText}>{long && !open ? lines.slice(0, LINES).join("\n") : text}</div>
      {long && <button type="button" style={{ ...btn, marginTop: 4 }} aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Show less" : `Show all ${lines.length} lines`}</button>}
    </>
  );
}

/** The agent's review is only here until somebody keeps it. Nothing is kept unasked: whoever sees the change can read it. */
function KeepReview({ review, onKeep }) {
  const [state, setState] = useState(null); // "busy" or what went wrong
  const keep = async () => {
    setState("busy");
    try {
      await onKeep(review);
      setState(null);
    } catch (e) {
      setState(e.message || "It could not be kept");
    }
  };
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-start", gap: 6, padding: "10px 12px" }}>
      <button type="button" style={btn} disabled={state === "busy"} onClick={keep}>{state === "busy" ? "Posting" : "Post as comments on the pull request"}</button>
      <span style={{ fontSize: 12, color: "var(--havn-text-secondary)" }}>Each remark goes to its line. Everybody who sees the pull request can read them.</span>
      {state && state !== "busy" && <span role="alert" style={{ fontSize: 12, color: "var(--havn-red)" }}>{state}</span>}
    </div>
  );
}

export function MessageLog({
  onOpenFile, onSelectTable, showConfirm, selectedAgent, messagesEndRef, availableAgents,
  onFileChangedRef, agentAvailability, messages, isStreaming, groupedMessages, review, onKeepReview,
}) {
  return (
    <div style={st.log}>
      {messages.length === 0 && (() => {
        const noneAvailable = availableAgents && availableAgents.every((a) => !a.available);
        const currentAgent = AGENTS.find((a) => a.id === selectedAgent);
        const currentAvailable = agentAvailability[selectedAgent] !== false;
        if (noneAvailable) {
          return (
            <div style={st.emptyState}>
              <div style={st.emptyTitle}>No agents installed</div>
              <div style={st.emptyBody}>
                Install a coding agent CLI to get started:
              </div>
              {AGENTS.map((a) => (
                <div key={a.id} style={st.installHint}>
                  <span style={st.installName}>{a.name}</span>
                  <code style={st.installCmd}>{a.install}</code>
                </div>
              ))}
              <div style={st.emptyBody}>Then restart the havn server.</div>
            </div>
          );
        }
        if (!currentAvailable && currentAgent) {
          return (
            <div style={st.emptyState}>
              <div style={st.emptyTitle}>{currentAgent.name} not installed</div>
              <div style={st.installHint}>
                <code style={st.installCmd}>{currentAgent.install}</code>
              </div>
              <div style={st.emptyBody}>Then restart the havn server.</div>
            </div>
          );
        }
        return <div style={st.placeholder}>Ask the agent to edit your project.</div>;
      })()}
      {groupedMessages.map((msg, i) => {
        // Tool use cluster
        if (msg._type === "tool_group") {
          return (
            <div key={i} style={st.toolGroup}>
              <span style={{ ...st.indicator, background: "var(--havn-purple)" }} />
              <span style={st.toolList}>
                {msg.tools.map((t, j) => (
                  <ToolEntry key={j} tool={t} />
                ))}
              </span>
            </div>
          );
        }

        if (msg.role === "changeset") {
          return (
            <div key={`cs-${msg.changeset.id}`} style={{ margin: "6px 0" }}>
              <ChangeSetCard
                showConfirm={showConfirm}
                changeset={msg.changeset}
                onOpenFile={onOpenFile}
                onChanged={(next) => {
                  if (next.status === "applied") onFileChangedRef.current?.();
                }}
              />
            </div>
          );
        }

        // User message
        if (msg.role === "user") {
          return (
            <div key={i} style={st.userEntry}>
              <div style={st.entryHeader}>
                <span style={st.ts}>{msg.ts}</span>
              </div>
              <Sent text={msg.content} />
            </div>
          );
        }

        // Assistant text
        if (msg.role === "assistant" && msg.chunkType !== "tool_use") {
          return (
            <div key={i} style={st.assistantEntry}>
              <div style={st.assistantBody}>
                {renderMarkdown(msg.content, { onOpenFile, onSelectTable })}
                {msg.streaming ? <span style={st.cursor}>{"\u2588"}</span> : null}
              </div>
            </div>
          );
        }

        // System
        if (msg.role === "system") {
          return (
            <div key={i} style={st.entry}>
              <span style={st.ts}>{msg.ts}</span>
              <span style={{ ...st.indicator, background: "var(--havn-text-dim)" }} />
              <span style={st.systemText}>{msg.content}</span>
            </div>
          );
        }

        // Error
        if (msg.role === "error") {
          return (
            <div key={i} style={st.entry}>
              <span style={st.ts}>{msg.ts}</span>
              <span style={{ ...st.indicator, background: "var(--havn-red)" }} />
              <span style={st.errorText}>{msg.content}</span>
            </div>
          );
        }

        return null;
      })}
      {isStreaming && (() => {
        const last = groupedMessages[groupedMessages.length - 1];
        const showSpinner = !last || last.role !== "assistant" || last.chunkType === "tool_use" || last._type === "tool_group";
        return showSpinner ? (
          <div style={st.loadingEntry}>
            <span style={st.loadingDots} />
            <span style={st.loadingText}>Working...</span>
          </div>
        ) : null;
      })()}
      {review && <KeepReview review={review} onKeep={onKeepReview} />}
      <div ref={messagesEndRef} />
    </div>
  );
}

import React from "react";
import ChangeSetCard from "../ChangeSetCard";
import { AGENTS } from "./agents";
import { st } from "./styles";
import { ToolEntry } from "./ToolEntry";
import { renderMarkdown } from "./markdown";

export function MessageLog({
  onOpenFile, onSelectTable, showConfirm, selectedAgent, messagesEndRef, availableAgents,
  onFileChangedRef, agentAvailability, messages, isStreaming, groupedMessages,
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
              <div style={st.userText}>{msg.content}</div>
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
      <div ref={messagesEndRef} />
    </div>
  );
}

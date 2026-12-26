import React from "react";
import { AGENTS, MODE_INFO } from "./agents";
import { st } from "./styles";

export function AgentInput({
  selectedAgent, input, setInput, textareaRef, sendMessage, toggleMode, changeModel, isConnected,
  isStreaming, permissionMode, selectedModel, refused,
}) {
  return (
    <div style={st.inputArea}>
      <textarea
        ref={textareaRef}
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !isStreaming) {
            e.preventDefault();
            sendMessage();
          }
        }}
        placeholder={isConnected ? "Ask the agent\u2026" : refused ? "Not available" : "Connecting\u2026"}
        disabled={!isConnected}
        style={st.textarea}
        rows={3}
      />
      <div style={st.inputActions}>
        <button
          onClick={toggleMode}
          style={{
            ...st.modeBtn,
            ...(permissionMode === "ask" ? st.modeBtnAsk : st.modeBtnAuto),
          }}
          title={MODE_INFO[permissionMode]?.title || MODE_INFO.review.title}
        >
          <span style={st.modeDot(permissionMode !== "ask")} />
          {MODE_INFO[permissionMode]?.label || "Review"}
        </button>
        {(() => {
          const agent = AGENTS.find((a) => a.id === selectedAgent);
          if (!agent?.models || agent.models.length <= 1) return null;
          return (
            <select
              value={selectedModel}
              onChange={(e) => changeModel(e.target.value)}
              style={st.modelSelect}
              title="Model"
            >
              {agent.models.map((m) => (
                <option key={m.id} value={m.id}>{m.label}</option>
              ))}
            </select>
          );
        })()}
        <button
          onClick={sendMessage}
          disabled={!isConnected || isStreaming || !input.trim()}
          style={{
            ...st.sendBtn,
            opacity: !isConnected || isStreaming || !input.trim() ? 0.35 : 1,
          }}
        >
          {isStreaming ? "\u2026" : "Send"}
        </button>
      </div>
    </div>
  );
}

import { AGENTS, MODE_INFO } from "./agents";
import { st } from "./styles";
import { $t } from "../words";

const option = (m) => <option key={m.id} value={m.id}>{m.label ?? (m.id ? m.name : `${$t("Default")} (${m.name})`)}</option>;

/** The models the agent says it has (``given``), or those known here, with the older ones by themselves. */
function ModelSelect({ given, agent, value, onChange }) {
  const models = given?.length ? given : AGENTS.find((a) => a.id === agent)?.models ?? [];
  if (models.length <= 1) return null;
  const older = models.filter((m) => m.older);
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} style={st.modelSelect} title="Model">
      {models.filter((m) => !m.older).map(option)}
      {older.length > 0 && <optgroup label={$t("Older")}>{older.map(option)}</optgroup>}
    </select>
  );
}

export function AgentInput({
  selectedAgent, input, setInput, textareaRef, sendMessage, toggleMode, changeModel, isConnected,
  isStreaming, permissionMode, selectedModel, refused, models,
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
        <ModelSelect given={models} agent={selectedAgent} value={selectedModel} onChange={changeModel} />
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

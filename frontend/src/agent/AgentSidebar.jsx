import { useState, useRef, useEffect } from "react";
import { together } from "../parts";
import { AGENTS, timestamp, MODE_NEXT } from "./agents";
import { reviewToKeep } from "./reviewToKeep";
import { st } from "./styles";
import { useAgentConnections } from "./useAgentConnections";
import { MessageLog } from "./MessageLog";
import { AgentInput } from "./AgentInput";

const DRAFT = "havn_agent_draft";

export default function AgentSidebar({ isOpen, onToggle, onFileChanged, onOpenFile, onSelectTable, pendingPrompt, onPromptConsumed, onListeningChange, showConfirm, place }) {
  const [selectedAgent, setSelectedAgent] = useState("claude");
  // A half-written question is there when the panel is opened again. A logout empties it.
  const [input, setText] = useState(() => sessionStorage.getItem(DRAFT) || "");
  const setInput = (text) => { setText(text); sessionStorage.setItem(DRAFT, text); };
  const messagesEndRef = useRef(null);
  const textareaRef = useRef(null);
  // Read when a message is sent: the prompt listener below outlives a tab change.
  const placeRef = useRef(place);
  placeRef.current = place;
  const { availableAgents, models, agentStates, socketsRef, onFileChangedRef, updateAgent } = useAgentConnections({ isOpen, onFileChanged });

  // Current agent shorthand
  const cur = agentStates[selectedAgent] || { messages: [], isConnected: false, isStreaming: false, permissionMode: "review", selectedModel: "" };

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [cur.messages]);

  const sendMessage = () => {
    if (!input.trim() || !cur.isConnected || cur.isStreaming) return;
    const ws = socketsRef.current[selectedAgent];
    if (!ws || ws.readyState !== WebSocket.OPEN) return;

    updateAgent(selectedAgent, (s) => ({
      ...s,
      messages: [...s.messages, { role: "user", content: input, ts: timestamp() }],
      isStreaming: true,
    }));
    ws.send(JSON.stringify({ type: "message", message: input, context: placeRef.current }));
    setInput("");
    setTimeout(() => textareaRef.current?.focus(), 0);
  };

  /** Send what another page asks for, or keep it until the agent is connected and free. */
  const [waiting, setWaiting] = useState(null);
  const absent = cur.refused || !!availableAgents?.some((a) => a.id === selectedAgent && a.available === false);
  const ask = (detail) => {
    const ws = socketsRef.current[selectedAgent];
    if (absent) { setInput(detail.prompt); return; }
    if (!ws || ws.readyState !== WebSocket.OPEN || !cur.isConnected || cur.isStreaming) { setWaiting(detail); return; }
    updateAgent(selectedAgent, (s) => ({
      ...s,
      messages: [...s.messages, { role: "user", content: detail.prompt, ts: timestamp(), ...(detail.prId ? { prId: detail.prId } : null) }],
      isStreaming: true,
    }));
    ws.send(JSON.stringify({ type: "message", message: detail.prompt, context: placeRef.current }));
  };
  useEffect(() => {
    if (!waiting || !(absent || (cur.isConnected && !cur.isStreaming))) return;
    setWaiting(null);
    ask(waiting);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [waiting, selectedAgent, cur.isConnected, cur.isStreaming, absent]);

  // Programmatic prompt hook: other panels (e.g. ReviewsPanel's AI Review
  // button) can dispatch a 'havn-agent-send' CustomEvent with { detail:
  // { prompt } } to submit a message through the current agent connection.
  // Note: this listener only fires while the sidebar is mounted. Before that
  // App.jsx queues the prompt, opens the sidebar and passes it in as
  // pendingPrompt (see onListeningChange below).
  useEffect(() => {
    const handler = (e) => {
      if (e?.detail?.prompt && typeof e.detail.prompt === "string") ask(e.detail);
    };
    window.addEventListener("havn-agent-send", handler);
    return () => window.removeEventListener("havn-agent-send", handler);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedAgent, cur.isStreaming, cur.isConnected, absent]);

  // Tell App the listener above is in place (declared after it, so it runs
  // after it). Until then App queues a 'havn-agent-send' prompt itself, which
  // covers an event sent while this chunk was still downloading.
  useEffect(() => {
    onListeningChange?.(true);
    return () => onListeningChange?.(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Consume a pending prompt queued by App.jsx when the sidebar was closed.
  // The parent stores the prompt in a ref and passes it as a prop so we can
  // pick it up reliably after mount — no setTimeout race.
  useEffect(() => {
    if (!pendingPrompt?.prompt || !isOpen) return;
    ask(pendingPrompt);
    onPromptConsumed?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingPrompt, isOpen]);

  const keepReview = async ({ prId, text }) => {
    const name = AGENTS.find((a) => a.id === selectedAgent)?.name || selectedAgent;
    const kept = await together.keepReview(prId, text, name);
    updateAgent(selectedAgent, (s) => ({
      ...s,
      messages: [
        ...s.messages.map((m) => (m.prId === prId ? { ...m, prId: null } : m)),
        { role: "system", content: `Posted on the pull request, ${kept.length} ${kept.length === 1 ? "comment" : "comments"}`, ts: timestamp() },
      ],
    }));
    window.dispatchEvent(new CustomEvent("havn-change-updated", { detail: { prId } }));
  };

  const switchAgent = (agentId) => {
    if (agentId === selectedAgent) return;
    setSelectedAgent(agentId);
  };

  const toggleMode = () => {
    const newMode = MODE_NEXT[cur.permissionMode] || "review";
    updateAgent(selectedAgent, { permissionMode: newMode });
    const ws = socketsRef.current[selectedAgent];
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "set_mode", mode: newMode }));
    }
  };

  const changeModel = (modelId) => {
    updateAgent(selectedAgent, { selectedModel: modelId });
    const ws = socketsRef.current[selectedAgent];
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "set_model", model: modelId }));
    }
  };

  if (!isOpen) return null;

  const agentAvailability = {};
  if (availableAgents) {
    for (const a of availableAgents) agentAvailability[a.id] = a.available;
  }

  const { messages, isConnected, isStreaming, permissionMode, selectedModel } = cur;

  // Group consecutive tool_use messages into clusters
  const groupedMessages = [];
  for (const msg of messages) {
    if (msg.role === "assistant" && msg.chunkType === "tool_use") {
      const prev = groupedMessages[groupedMessages.length - 1];
      if (prev && prev._type === "tool_group") {
        prev.tools.push({ name: msg.content, detail: msg.detail, toolInput: msg.toolInput });
        prev.ts = msg.ts;
      } else {
        groupedMessages.push({
          _type: "tool_group",
          tools: [{ name: msg.content, detail: msg.detail, toolInput: msg.toolInput }],
          ts: msg.ts,
        });
      }
    } else {
      groupedMessages.push(msg);
    }
  }

  return (
    <div style={st.sidebar} data-havn-agent-sidebar="">
      <style>{`@keyframes pulse { 0%, 100% { opacity: 0.3; } 50% { opacity: 1; } }`}</style>
      {/* Header */}
      <div style={st.header}>
        <span style={st.headerTitle}>AGENT</span>
        <span style={st.headerStatus}>
          <span
            style={{
              ...st.statusDot,
              background: isConnected ? "var(--havn-green)" : "var(--havn-text-dim)",
            }}
          />
          {isConnected ? "Connected" : cur.refused ? "Not available" : "Connecting\u2026"}
        </span>
        <div style={{ display: "flex", gap: "2px", alignItems: "center", marginLeft: "auto" }}>
          {messages.length > 0 && (
            <button onClick={() => updateAgent(selectedAgent, { messages: [] })} style={st.clearBtn}>Clear</button>
          )}
          <button onClick={onToggle} style={st.closeBtn} title="Close agent sidebar">{"\u00D7"}</button>
        </div>
      </div>

      {/* Agent picker */}
      <div style={st.picker}>
        {AGENTS.map((agent) => {
          const available = agentAvailability[agent.id] !== false;
          const isActive = selectedAgent === agent.id;
          return (
            <button
              aria-pressed={isActive}
              key={agent.id}
              data-havn-tab=""
              data-havn-active={isActive ? "true" : "false"}
              style={{
                ...st.agentTab,
                ...(isActive ? st.agentTabActive : {}),
                opacity: available ? 1 : 0.35,
              }}
              onClick={() => available && switchAgent(agent.id)}
              title={available ? agent.name : `${agent.name} (not installed)`}
              disabled={!available}
            >
              {agent.name}
            </button>
          );
        })}
      </div>

      {/* Message log */}
      <MessageLog
        onOpenFile={onOpenFile} onSelectTable={onSelectTable} showConfirm={showConfirm}
        selectedAgent={selectedAgent} messagesEndRef={messagesEndRef}
        availableAgents={availableAgents} onFileChangedRef={onFileChangedRef}
        agentAvailability={agentAvailability} messages={messages} isStreaming={isStreaming}
        groupedMessages={groupedMessages}
        review={reviewToKeep(messages, isStreaming)} onKeepReview={keepReview}
      />

      {/* Input + mode toggle */}
      <AgentInput
        models={models[selectedAgent]}
        selectedAgent={selectedAgent} input={input} setInput={setInput} textareaRef={textareaRef}
        sendMessage={sendMessage} toggleMode={toggleMode} changeModel={changeModel}
        isConnected={isConnected} isStreaming={isStreaming} permissionMode={permissionMode}
        selectedModel={selectedModel} refused={cur.refused}
      />
    </div>
  );
}

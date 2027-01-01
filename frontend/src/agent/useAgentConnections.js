import { useState, useRef, useEffect, useCallback } from "react";
import { api } from "../api";
import { navigationForAgent } from "../navigation";
import { AGENTS, timestamp } from "./agents";

// The server's close code for a user who may not use the agent (routes/agent.py).
const REFUSED = 4003;
const UNCONFINED = "This server's system cannot close the warehouse file to the agent. What it reads through havn is masked, and it is told to read no other way.";

/** One WebSocket per agent while the sidebar is open, and what each has said so far. */
export function useAgentConnections({ isOpen, onFileChanged }) {
  const [availableAgents, setAvailableAgents] = useState(null);
  const [models, setModels] = useState({});
  // Per-agent state: { messages, isConnected, isStreaming, permissionMode, selectedModel }
  const [agentStates, setAgentStates] = useState(() => {
    const init = {};
    let saved = {};
    try {
      const raw = sessionStorage.getItem('havn_agent_messages');
      if (raw) saved = JSON.parse(raw);
    } catch {}
    for (const a of AGENTS) {
      const savedMessages = (saved[a.id] && saved[a.id].messages) || [];
      init[a.id] = { messages: savedMessages, isConnected: false, isStreaming: false, permissionMode: "review", selectedModel: "" };
    }
    return init;
  });
  // Per-agent WebSocket refs
  const socketsRef = useRef({});
  const reconnectsRef = useRef({});
  const intentionalCloseRef = useRef({});
  const isOpenRef = useRef(isOpen);
  const onFileChangedRef = useRef(onFileChanged);
  const agentStatesRef = useRef(agentStates);
  isOpenRef.current = isOpen;
  onFileChangedRef.current = onFileChanged;
  agentStatesRef.current = agentStates;

  // Helpers to update per-agent state
  const updateAgent = useCallback((agentId, updater) => {
    setAgentStates((prev) => ({ ...prev, [agentId]: typeof updater === "function" ? updater(prev[agentId]) : { ...prev[agentId], ...updater } }));
  }, []);

  // Persist agent messages to sessionStorage (debounced to avoid serializing
  // on every streaming chunk).
  useEffect(() => {
    const timer = setTimeout(() => {
      try {
        const toSave = {};
        for (const [id, state] of Object.entries(agentStates)) {
          const msgs = state.messages || [];
          toSave[id] = { messages: msgs.length > 200 ? msgs.slice(-200) : msgs };
        }
        sessionStorage.setItem('havn_agent_messages', JSON.stringify(toSave));
      } catch { /* quota exceeded or session disabled */ }
    }, 500);
    return () => clearTimeout(timer);
  }, [agentStates]);

  useEffect(() => {
    // Goes through the api client so the bearer token is attached; a bare
    // fetch() 401s as soon as the server runs with --auth.
    api.listAgents()
      .then(setAvailableAgents)
      .catch(() => {});
    api.listAgentModels()
      .then(setModels)
      .catch(() => {}); // the list in agents.js does
  }, []);

  const connectAgent = useCallback((agentId) => {
    // Close existing connection for this agent
    if (socketsRef.current[agentId]) {
      intentionalCloseRef.current[agentId] = true;
      socketsRef.current[agentId].close();
    }

    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    // WebSockets can't carry an Authorization header, so the server reads the
    // token from a query parameter (deps.py authenticate_websocket). Without
    // it, `havn serve --auth` closes the socket with 4001 and onclose retries
    // every 3s forever, leaving the sidebar stuck on "Connecting...".
    const wsToken = api.getToken();
    const wsQuery = wsToken ? `?token=${encodeURIComponent(wsToken)}` : "";
    const ws = new WebSocket(`${protocol}//${window.location.host}/ws/agent${wsQuery}`);
    socketsRef.current[agentId] = ws;

    ws.onopen = () => {
      const st = agentStatesRef.current[agentId] || {};
      ws.send(JSON.stringify({ type: "start", agent: agentId, model: st.selectedModel || "", mode: st.permissionMode || "review", navigation: navigationForAgent() }));
    };

    ws.onmessage = (event) => {
      let data;
      try {
        data = JSON.parse(event.data);
      } catch {
        // A malformed frame shouldn't take down message handling for the rest
        // of the session.
        return;
      }

      if (data.type === "ready") {
        updateAgent(agentId, (s) => {
          // Only show "connected" on first connection, not on reconnects after refresh
          const hasHistory = s.messages.length > 0;
          return {
            ...s,
            isConnected: true,
            messages: hasHistory ? s.messages : [
              ...s.messages,
              { role: "system", content: `${AGENTS.find((a) => a.id === data.agent)?.name || data.agent} connected`, ts: timestamp() },
              ...(data.confined === false ? [{ role: "system", content: UNCONFINED, ts: timestamp() }] : []),
            ],
          };
        });
      } else if (data.type === "mode_changed") {
        updateAgent(agentId, { permissionMode: data.mode });
      } else if (data.type === "changeset" && data.changeset) {
        // One card per change set: a newer revision or report replaces it.
        const cs = data.changeset;
        updateAgent(agentId, (s) => {
          const others = s.messages.filter((m) => !(m.role === "changeset" && m.changeset?.id === cs.id));
          return { ...s, messages: [...others, { role: "changeset", changeset: cs, ts: timestamp() }] };
        });
      } else if (data.type === "changeset_ignored") {
        updateAgent(agentId, (s) => ({
          ...s,
          messages: [...s.messages, { role: "system", content: `Not carried over (outside model files): ${(data.paths || []).join(", ")}`, ts: timestamp() }],
        }));
      } else if (data.type === "model_changed") {
        updateAgent(agentId, { selectedModel: data.model });
      } else if (data.type === "chunk") {
        if (data.chunk_type === "tool_use" && /^(Edit|Write)$/.test(data.content) && onFileChangedRef.current) {
          setTimeout(() => onFileChangedRef.current?.(), 500);
        }
        updateAgent(agentId, (s) => {
          const prev = s.messages;
          const last = prev[prev.length - 1];
          let newMessages;

          if (data.chunk_type === "tool_use") {
            const updated = last && last.streaming ? [...prev.slice(0, -1), { ...last, streaming: false }] : [...prev];
            newMessages = [...updated, { role: "assistant", content: data.content, detail: data.detail || "", toolInput: data.tool_input || null, chunkType: "tool_use", streaming: false, ts: timestamp() }];
          } else if (last && last.role === "assistant" && last.streaming && last.chunkType === "text") {
            newMessages = [...prev.slice(0, -1), { ...last, content: last.content + data.content }];
          } else {
            const updated = last && last.streaming ? [...prev.slice(0, -1), { ...last, streaming: false }] : [...prev];
            newMessages = [...updated, { role: "assistant", content: data.content, chunkType: data.chunk_type || "text", streaming: true, ts: timestamp() }];
          }
          return { ...s, messages: newMessages };
        });
      } else if (data.type === "done") {
        updateAgent(agentId, (s) => {
          const last = s.messages[s.messages.length - 1];
          const messages = last && last.streaming ? [...s.messages.slice(0, -1), { ...last, streaming: false }] : s.messages;
          return { ...s, isStreaming: false, messages };
        });
      } else if (data.type === "error") {
        updateAgent(agentId, (s) => ({
          ...s,
          isStreaming: false,
          messages: [...s.messages, { role: "error", content: data.message, ts: timestamp() }],
        }));
      }
    };

    ws.onclose = (event) => {
      if (event?.code === REFUSED) {
        // Asking again gets the same answer, so say it once and stop.
        updateAgent(agentId, (s) => ({
          ...s, isConnected: false, isStreaming: false, refused: true,
          messages: s.refused ? s.messages : [...s.messages, { role: "error", content: event.reason || "You do not have access to the agent.", ts: timestamp() }],
        }));
        return;
      }
      // A dropped socket never sends "done", so end the stream here; otherwise
      // the input stays locked and the last bubble keeps its cursor forever.
      updateAgent(agentId, (s) => {
        const last = s.messages[s.messages.length - 1];
        const messages = last && last.streaming ? [...s.messages.slice(0, -1), { ...last, streaming: false }] : s.messages;
        return { ...s, isConnected: false, isStreaming: false, messages };
      });
      if (intentionalCloseRef.current[agentId]) {
        intentionalCloseRef.current[agentId] = false;
        return;
      }
      reconnectsRef.current[agentId] = setTimeout(() => {
        if (isOpenRef.current) connectAgent(agentId);
      }, 3000);
    };

    ws.onerror = () => {
      updateAgent(agentId, { isConnected: false });
    };
  }, [updateAgent]);

  // Connect all available agents when sidebar opens
  useEffect(() => {
    if (isOpen) {
      for (const a of AGENTS) {
        if (!socketsRef.current[a.id] || socketsRef.current[a.id].readyState > WebSocket.OPEN) {
          connectAgent(a.id);
        }
      }
    } else {
      for (const a of AGENTS) {
        clearTimeout(reconnectsRef.current[a.id]);
        if (socketsRef.current[a.id]) {
          intentionalCloseRef.current[a.id] = true;
          socketsRef.current[a.id].close();
          socketsRef.current[a.id] = null;
        }
      }
    }
    return () => {
      for (const a of AGENTS) {
        clearTimeout(reconnectsRef.current[a.id]);
        if (socketsRef.current[a.id]) {
          intentionalCloseRef.current[a.id] = true;
          socketsRef.current[a.id].close();
          socketsRef.current[a.id] = null;
        }
      }
    };
  }, [isOpen, connectAgent]);

  return { availableAgents, models, agentStates, socketsRef, onFileChangedRef, updateAgent };
}

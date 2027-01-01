export const AGENTS = [
  {
    id: "claude", name: "Claude Code", install: "npm install -g @anthropic-ai/claude-code",
    // Claude Code says itself which it has (useAgentConnections). Until then, the names that always are the newest.
    models: [
      { id: "", label: "Default" },
      { id: "opus", label: "Opus" },
      { id: "fable", label: "Fable" },
      { id: "sonnet", label: "Sonnet" },
      { id: "haiku", label: "Haiku" },
    ],
  },
  {
    id: "codex", name: "Codex", install: "npm install -g @openai/codex",
    models: [
      { id: "", label: "Default (GPT-5.5)" },
      { id: "gpt-5.5", label: "GPT-5.5" },
      { id: "gpt-5.4", label: "GPT-5.4" },
      { id: "gpt-5.4-mini", label: "GPT-5.4 Mini" },
      { id: "gpt-5.3-codex", label: "GPT-5.3 Codex" },
      { id: "gpt-5.2", label: "GPT-5.2" },
    ],
  },
  {
    id: "gemini", name: "Gemini CLI", install: "npm install -g @google/gemini-cli",
    models: [
      { id: "gemini-3-flash-preview", label: "3 Flash" },
      { id: "gemini-3-pro-preview", label: "3 Pro" },
      { id: "", label: "Auto (Gemini 3)" },
      { id: "gemini-2.5-flash", label: "2.5 Flash" },
      { id: "gemini-2.5-pro", label: "2.5 Pro" },
    ],
  },
];

// Review: the agent edits a copy and its changes come back as a verified
// change set. Auto: it writes project files directly. Ask: read-only.
export const MODE_INFO = {
  review: { label: "Review", title: "Review mode: edits are verified as a change set before you apply them" },
  auto: { label: "Auto", title: "Auto mode: agent can read and write project files directly" },
  ask: { label: "Ask", title: "Ask mode: agent can read files and data, and changes nothing" },
};
export const MODE_NEXT = { review: "auto", auto: "ask", ask: "review" };

export function timestamp() {
  const d = new Date();
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

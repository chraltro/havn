/**
 * The review an agent just gave of a change: { prId, text }, or null.
 *
 * What it said after its last tool is the answer; before that it tells what it is doing.
 */
export function reviewToKeep(messages, isStreaming) {
  if (isStreaming) return null;
  const at = messages.findLastIndex((m) => m.role === "user");
  if (at < 0 || !messages[at].prId) return null;
  const said = messages.slice(at + 1);
  if (said.some((m) => m.role === "error")) return null;
  const answer = said.slice(said.findLastIndex((m) => m.chunkType === "tool_use") + 1);
  const text = answer.filter((m) => m.role === "assistant").map((m) => m.content).join("\n\n").trim();
  return text ? { prId: messages[at].prId, text } : null;
}

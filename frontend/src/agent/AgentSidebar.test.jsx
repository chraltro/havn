import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";
import AgentSidebar from "./AgentSidebar";

// Mock WebSocket
class MockWebSocket {
  static instances = [];

  constructor(url) {
    this.url = url;
    this.readyState = 0; // CONNECTING
    this.sentMessages = [];
    this._closed = false;
    MockWebSocket.instances.push(this);
    // Auto-connect
    setTimeout(() => {
      this.readyState = 1; // OPEN
      if (this.onopen) this.onopen();
    }, 0);
  }

  send(data) {
    this.sentMessages.push(JSON.parse(data));
  }

  close() {
    this._closed = true;
    this.readyState = 3; // CLOSED
    if (this.onclose) this.onclose();
  }

  // Helper to simulate server messages
  _receive(data) {
    if (this.onmessage) {
      this.onmessage({ data: JSON.stringify(data) });
    }
  }
}

const keepReview = vi.hoisted(() => vi.fn(() => Promise.resolve([{ id: "c1" }])));
vi.mock("../parts", () => ({ together: { keepReview } }));

// Mock fetch for /api/agents
const mockAgents = [
  { id: "claude", name: "Claude Code", available: true },
  { id: "codex", name: "Codex", available: false },
  { id: "gemini", name: "Gemini CLI", available: true },
];

describe("AgentSidebar", () => {
  let originalWebSocket;
  let originalFetch;

  beforeEach(() => {
    MockWebSocket.instances = [];
    sessionStorage.clear();
    originalWebSocket = global.WebSocket;
    global.WebSocket = MockWebSocket;
    // Also set WebSocket.OPEN constant
    global.WebSocket.OPEN = 1;

    originalFetch = global.fetch;
    global.fetch = vi.fn(() =>
      Promise.resolve({ json: () => Promise.resolve(mockAgents) })
    );

    // jsdom doesn't implement scrollIntoView
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    global.WebSocket = originalWebSocket;
    global.fetch = originalFetch;
  });

  it("renders nothing when closed", () => {
    const { container } = render(
      <AgentSidebar isOpen={false} onToggle={() => {}} />
    );
    expect(container.innerHTML).toBe("");
  });

  it("renders sidebar when open", () => {
    render(<AgentSidebar isOpen={true} onToggle={() => {}} />);
    expect(screen.getByText("AGENT")).toBeInTheDocument();
    expect(screen.getByText("Claude Code")).toBeInTheDocument();
    expect(screen.getByText("Codex")).toBeInTheDocument();
    expect(screen.getByText("Gemini CLI")).toBeInTheDocument();
  });

  it("has the models the agent says it has, the older ones by themselves", async () => {
    const claude = [{ id: "", name: "Opus 7.1", older: false }, { id: "opus", name: "Opus 7.1", older: false }, { id: "claude-opus-5-6", name: "Opus 5.6", older: true }];
    global.fetch = vi.fn((url) => Promise.resolve({ ok: true, json: () => Promise.resolve(String(url).endsWith("/agents/models") ? { claude } : mockAgents) }));
    render(<AgentSidebar isOpen={true} onToggle={() => {}} />);
    const shown = () => [...screen.getByTitle("Model").options].map((o) => o.textContent);
    expect(shown()).toEqual(["Default", "Opus", "Fable", "Sonnet", "Haiku"]);
    await vi.waitFor(() => expect(shown()).toEqual(["Default (Opus 7.1)", "Opus 7.1", "Opus 5.6"]));
    expect(screen.getByRole("group", { name: "Older" })).toHaveTextContent("Opus 5.6");
  });

  it("shows empty state initially", () => {
    render(<AgentSidebar isOpen={true} onToggle={() => {}} />);
    expect(
      screen.getByText("Ask the agent to edit your project.")
    ).toBeInTheDocument();
  });

  it("shows connecting status initially", () => {
    render(<AgentSidebar isOpen={true} onToggle={() => {}} />);
    expect(screen.getByText("Connecting\u2026")).toBeInTheDocument();
  });

  it("calls onToggle when close button clicked", () => {
    const onToggle = vi.fn();
    render(<AgentSidebar isOpen={true} onToggle={onToggle} />);
    fireEvent.click(screen.getByTitle("Close agent sidebar"));
    expect(onToggle).toHaveBeenCalledTimes(1);
  });

  it("creates WebSocket connection on open", async () => {
    render(<AgentSidebar isOpen={true} onToggle={() => {}} />);
    await new Promise((r) => setTimeout(r, 10));
    expect(MockWebSocket.instances.length).toBeGreaterThanOrEqual(1);
    const ws = MockWebSocket.instances[0];
    expect(ws.url).toContain("/ws/agent");
  });

  it("sends start message on WebSocket open", async () => {
    render(<AgentSidebar isOpen={true} onToggle={() => {}} />);
    await new Promise((r) => setTimeout(r, 10));
    const ws = MockWebSocket.instances[0];
    expect(ws.sentMessages.length).toBeGreaterThanOrEqual(1);
    expect(ws.sentMessages[0]).toMatchObject({
      type: "start",
      agent: "claude",
    });
  });

  it("fetches available agents on mount", async () => {
    render(<AgentSidebar isOpen={true} onToggle={() => {}} />);
    await new Promise((r) => setTimeout(r, 10));
    // The request goes through the api client (api.listAgents), which attaches
    // the bearer token and a timeout signal, so fetch gets an options object
    // alongside the URL.
    expect(global.fetch).toHaveBeenCalledWith(
      "/api/agents",
      expect.objectContaining({
        headers: expect.objectContaining({ "Content-Type": "application/json" }),
      })
    );
  });

  it("uses data-havn attributes for styling hooks", () => {
    const { container } = render(
      <AgentSidebar isOpen={true} onToggle={() => {}} />
    );
    expect(container.querySelector("[data-havn-agent-sidebar]")).toBeTruthy();
    // Agent picker tabs use data-havn-tab
    const tabs = container.querySelectorAll("[data-havn-tab]");
    expect(tabs.length).toBe(3);
  });

  it("sends a review when the agent is ready, and keeps the answer on the change when asked", async () => {
    render(<AgentSidebar isOpen={true} onToggle={() => {}} pendingPrompt={{ prompt: "Read this", prId: "pr-1" }} onPromptConsumed={() => {}} />);
    await new Promise((r) => setTimeout(r, 10));
    const ws = MockWebSocket.instances[0];
    const sent = () => ws.sentMessages.filter((m) => m.type === "message");
    expect(sent()).toEqual([]);
    act(() => ws._receive({ type: "ready" }));
    expect(sent().map((m) => m.message)).toEqual(["Read this"]);

    act(() => ws._receive({ type: "chunk", content: "I will look." }));
    act(() => ws._receive({ type: "chunk", chunk_type: "tool_use", content: "Read" }));
    act(() => ws._receive({ type: "chunk", content: "a.sql:1: No name" }));
    expect(screen.queryByRole("button", { name: /Post as comments/ })).toBeNull();
    act(() => ws._receive({ type: "done" }));

    fireEvent.click(screen.getByRole("button", { name: "Post as comments on the pull request" }));
    expect(await screen.findByText("Posted on the pull request, 1 comment")).toBeInTheDocument();
    expect(keepReview).toHaveBeenCalledWith("pr-1", "a.sql:1: No name", "Claude Code");
    expect(screen.queryByRole("button", { name: /Post as comments/ })).toBeNull();
  });

  it("unlocks the input when the socket drops mid-stream", async () => {
    render(<AgentSidebar isOpen={true} onToggle={() => {}} />);
    await new Promise((r) => setTimeout(r, 10));
    const ws = MockWebSocket.instances[0];
    act(() => ws._receive({ type: "ready" }));

    fireEvent.change(screen.getByPlaceholderText("Ask the agent…"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    act(() => ws._receive({ type: "chunk", content: "partial" }));
    expect(screen.queryByRole("button", { name: "Send" })).toBeNull();

    // Unexpected drop: the server never got to send "done".
    act(() => { ws.readyState = 3; ws.onclose(); });
    expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument();
  });

  it("marks active agent tab", () => {
    const { container } = render(
      <AgentSidebar isOpen={true} onToggle={() => {}} />
    );
    const activeTab = container.querySelector('[data-havn-active="true"]');
    expect(activeTab).toBeTruthy();
    expect(activeTab.textContent).toBe("Claude Code");
  });

  it("opens the files and tables an answer names from the keyboard", async () => {
    const onOpenFile = vi.fn();
    const onSelectTable = vi.fn();
    render(<AgentSidebar isOpen={true} onToggle={() => {}} onOpenFile={onOpenFile} onSelectTable={onSelectTable} />);
    await new Promise((r) => setTimeout(r, 10));
    const ws = MockWebSocket.instances[0];
    act(() => ws._receive({ type: "ready" }));
    fireEvent.change(screen.getByPlaceholderText("Ask the agent…"), { target: { value: "where" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    act(() => ws._receive({ type: "chunk", content: "Edit `transform/silver/orders.sql` and read `gold.orders`." }));

    const file = screen.getByRole("button", { name: "Open transform/silver/orders.sql" });
    fireEvent.keyDown(file, { key: "Enter" });
    expect(onOpenFile).toHaveBeenCalledWith("transform/silver/orders.sql");

    const table = screen.getByRole("button", { name: "Show table gold.orders" });
    fireEvent.keyDown(table, { key: " " });
    expect(onSelectTable).toHaveBeenCalledWith("gold", "orders");
  });

  it("tells the server the menu, and what is open when a message is sent", async () => {
    const { rerender } = render(<AgentSidebar isOpen={true} onToggle={() => {}} place={{ tab: "Query", section: "Data" }} />);
    await new Promise((r) => setTimeout(r, 10));
    const ws = MockWebSocket.instances[0];
    expect(ws.sentMessages[0].navigation.map((s) => s.name)).toContain("Data");
    act(() => ws._receive({ type: "ready", confined: true }));
    rerender(<AgentSidebar isOpen={true} onToggle={() => {}} place={{ tab: "Tables", section: "Data", table: "gold.a" }} />);
    fireEvent.change(screen.getByPlaceholderText("Ask the agent…"), { target: { value: "what is this" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(ws.sentMessages.at(-1)).toEqual({
      type: "message", message: "what is this", context: { tab: "Tables", section: "Data", table: "gold.a" },
    });
  });

  it("says once why the agent is refused, and does not ask again", async () => {
    vi.useFakeTimers();
    try {
      render(<AgentSidebar isOpen={true} onToggle={() => {}} />);
      await act(() => vi.advanceTimersByTimeAsync(5));
      const ws = MockWebSocket.instances[0];
      const before = MockWebSocket.instances.length;
      act(() => ws.onclose({ code: 4003, reason: "A policy covers you." }));
      await act(() => vi.advanceTimersByTimeAsync(10000));
      expect(MockWebSocket.instances.length).toBe(before);
      expect(screen.getAllByText("A policy covers you.").length).toBe(1);
      expect(screen.queryByText("Connecting\u2026")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("says so where the server cannot close the data files to the agent", async () => {
    render(<AgentSidebar isOpen={true} onToggle={() => {}} />);
    await new Promise((r) => setTimeout(r, 10));
    act(() => MockWebSocket.instances[0]._receive({ type: "ready", agent: "claude", confined: false }));
    expect(screen.getByText(/cannot close the warehouse file/)).toBeInTheDocument();
  });
});

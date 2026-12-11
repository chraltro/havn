import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";

const listWikiPages = vi.fn();
const getWikiPage = vi.fn();

vi.mock("./api", () => ({
  api: {
    listWikiPages: (...args) => listWikiPages(...args),
    getWikiPage: (...args) => getWikiPage(...args),
  },
}));

const { default: WikiPanel } = await import("./WikiPanel");

beforeEach(() => {
  listWikiPages.mockReset();
  getWikiPage.mockReset();
  getWikiPage.mockImplementation(async (slug) => ({ slug, content: `# ${slug}` }));
});

describe("WikiPanel loading", () => {
  it("says the page list could not be loaded instead of showing an empty sidebar", async () => {
    listWikiPages.mockRejectedValueOnce(new Error("wiki index unreadable"));
    render(<WikiPanel />);

    expect((await screen.findByRole("alert")).textContent).toContain("Could not load pages: wiki index unreadable");

    listWikiPages.mockResolvedValue([{ slug: "index", title: "Welcome", category: "Getting Started" }]);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("button", { name: "Welcome" })).toBeInTheDocument();
  });

  it("keeps the page that was clicked last when an earlier response arrives late", async () => {
    listWikiPages.mockResolvedValue([
      { slug: "index", title: "Welcome", category: "Getting Started" },
      { slug: "a", title: "Page A", category: "Core Concepts" },
      { slug: "b", title: "Page B", category: "Core Concepts" },
    ]);
    render(<WikiPanel />);
    await screen.findByRole("button", { name: "Page A" });
    await screen.findByRole("heading", { name: "index" });

    let finishA;
    getWikiPage.mockImplementation((slug) => (
      slug === "a"
        ? new Promise((resolve) => { finishA = () => resolve({ slug: "a", content: "# Content of A" }); })
        : Promise.resolve({ slug, content: `# Content of ${slug.toUpperCase()}` })
    ));
    fireEvent.click(screen.getByRole("button", { name: "Page A" }));
    fireEvent.click(screen.getByRole("button", { name: "Page B" }));
    expect(await screen.findByRole("heading", { name: "Content of B" })).toBeInTheDocument();

    await act(async () => { finishA(); });
    expect(screen.getByRole("heading", { name: "Content of B" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Content of A" })).toBeNull();
  });
});

describe("WikiPanel sidebar", () => {  it("lists pages whose category is not in the fixed order", async () => {
    listWikiPages.mockResolvedValue([
      { slug: "index", title: "Welcome", category: "Getting Started" },
      { slug: "faq", title: "FAQ" }, // no category: grouped under "Other"
      { slug: "recipes", title: "Recipes", category: "Cookbook" },
    ]);
    render(<WikiPanel />);

    expect(await screen.findByRole("button", { name: "FAQ" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Recipes" })).toBeInTheDocument();
    expect(screen.getByText("Other")).toBeInTheDocument();
    expect(screen.getByText("Cookbook")).toBeInTheDocument();
  });

  it("renders page links as buttons that load the page", async () => {
    listWikiPages.mockResolvedValue([
      { slug: "index", title: "Welcome", category: "Getting Started" },
      { slug: "masking", title: "Masking", category: "Security" },
    ]);
    render(<WikiPanel />);

    const link = await screen.findByRole("button", { name: "Masking" });
    fireEvent.click(link);
    await waitFor(() => expect(getWikiPage).toHaveBeenCalledWith("masking"));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Masking" })).toHaveAttribute("aria-current", "page"),
    );
  });
});

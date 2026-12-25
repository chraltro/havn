import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { renderMarkdown } from "./markdown";

const show = (text, actions) => render(<div data-testid="md">{renderMarkdown(text, actions)}</div>);

describe("renderMarkdown", () => {
  it("renders code inside bold, as a link when it names a table", () => {
    const onSelectTable = vi.fn();
    show("Only **`silver.orders`** reads it", { onSelectTable });
    expect(screen.getByTestId("md").textContent).toBe("Only silver.orders reads it");
    fireEvent.click(screen.getByText("silver.orders"));
    expect(onSelectTable).toHaveBeenCalledWith("silver", "orders");
  });

  it("renders bold and code in table cells", () => {
    show("| **Model** | Reads |\n|---|---|\n| `a_model` | **two** |");
    expect(screen.getByRole("columnheader", { name: "Model" })).toBeInTheDocument();
    expect(screen.getByText("a_model").tagName).toBe("CODE");
    expect(screen.getByText("two").tagName).toBe("STRONG");
  });
});

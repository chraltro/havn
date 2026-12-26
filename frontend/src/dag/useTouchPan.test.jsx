import { describe, it, expect, vi } from "vitest";
import { renderHook } from "@testing-library/react";
import useTouchPan from "./useTouchPan";

const touches = (...points) => ({ touches: points.map(([clientX, clientY]) => ({ clientX, clientY })) });

function pan() {
  const set = { setScale: vi.fn(), setOffsetX: vi.fn(), setOffsetY: vi.fn() };
  const canvasRef = { current: { getBoundingClientRect: () => ({ left: 10, top: 20 }) } };
  const { result } = renderHook(() => useTouchPan({ canvasRef, scale: 1, offsetX: 100, offsetY: 50, ...set }));
  return { on: result.current, ...set };
}

describe("useTouchPan", () => {
  it("moves the graph with one finger", () => {
    const { on, setOffsetX, setOffsetY, setScale } = pan();
    on.onTouchStart(touches([50, 60]));
    on.onTouchMove(touches([80, 40]));
    expect(setOffsetX).toHaveBeenLastCalledWith(130);
    expect(setOffsetY).toHaveBeenLastCalledWith(30);
    expect(setScale).not.toHaveBeenCalled();
  });

  it("does not move for a tap that is not quite still", () => {
    const { on, setOffsetX } = pan();
    on.onTouchStart(touches([50, 60]));
    on.onTouchMove(touches([53, 62]));
    expect(setOffsetX).not.toHaveBeenCalled();
  });

  it("zooms around the point between two fingers, within the limits", () => {
    const { on, setScale, setOffsetX, setOffsetY } = pan();
    on.onTouchStart(touches([110, 120], [210, 120]));
    on.onTouchMove(touches([60, 120], [260, 120]));
    expect(setScale).toHaveBeenLastCalledWith(2);
    // The middle is at (150, 100) on the canvas, and the same spot of the graph stays under it.
    expect(setOffsetX).toHaveBeenLastCalledWith(150 - (150 - 100) * 2);
    expect(setOffsetY).toHaveBeenLastCalledWith(100 - (100 - 50) * 2);
    on.onTouchMove(touches([-900, 120], [1200, 120]));
    expect(setScale).toHaveBeenLastCalledWith(3);
  });
});

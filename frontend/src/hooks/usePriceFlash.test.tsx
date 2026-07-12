import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FLASH_MS, flashClass, usePriceFlash } from "./usePriceFlash";

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("usePriceFlash", () => {
  it("does not flash on the first observed price (a baseline is not a move)", () => {
    const { result } = renderHook(({ price }) => usePriceFlash(price), {
      initialProps: { price: 100 },
    });
    expect(result.current).toBeNull();
  });

  it("flashes UP on an uptick", () => {
    const { result, rerender } = renderHook(({ price }) => usePriceFlash(price), {
      initialProps: { price: 100 },
    });

    rerender({ price: 101 });
    expect(result.current).toBe("up");
    expect(flashClass(result.current)).toBe("flash-up");
  });

  it("flashes DOWN on a downtick", () => {
    const { result, rerender } = renderHook(({ price }) => usePriceFlash(price), {
      initialProps: { price: 100 },
    });

    rerender({ price: 99.5 });
    expect(result.current).toBe("down");
    expect(flashClass(result.current)).toBe("flash-down");
  });

  it("clears the flash after ~500ms so the CSS transition can fade it out", () => {
    const { result, rerender } = renderHook(({ price }) => usePriceFlash(price), {
      initialProps: { price: 100 },
    });

    rerender({ price: 101 });
    expect(result.current).toBe("up");

    act(() => {
      vi.advanceTimersByTime(FLASH_MS - 1);
    });
    expect(result.current).toBe("up"); // still lit just before the deadline

    act(() => {
      vi.advanceTimersByTime(2);
    });
    expect(result.current).toBeNull();
    expect(flashClass(result.current)).toBe("");
  });

  it("does NOT flash when the price is unchanged (an SSE frame is not a move)", () => {
    const { result, rerender } = renderHook(({ price }) => usePriceFlash(price), {
      initialProps: { price: 100 },
    });

    rerender({ price: 100 });
    expect(result.current).toBeNull();
  });

  it("re-flashes in the new direction when the price reverses mid-flash", () => {
    const { result, rerender } = renderHook(({ price }) => usePriceFlash(price), {
      initialProps: { price: 100 },
    });

    rerender({ price: 105 });
    expect(result.current).toBe("up");

    act(() => {
      vi.advanceTimersByTime(100);
    });
    rerender({ price: 102 });
    expect(result.current).toBe("down");

    // The first flash's timer must not clear the second flash early.
    act(() => {
      vi.advanceTimersByTime(FLASH_MS - 1);
    });
    expect(result.current).toBe("down");
  });

  it("stays quiet when the price is null (no tick yet)", () => {
    const { result, rerender } = renderHook(({ price }) => usePriceFlash(price), {
      initialProps: { price: null as number | null },
    });

    rerender({ price: 100 });
    expect(result.current).toBeNull(); // first real value is the baseline

    rerender({ price: 101 });
    expect(result.current).toBe("up");
  });
});

import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => {
  cleanup();
});

/*
 * Chart sizing in jsdom.
 *
 * jsdom gives every element a 0x0 box and has no ResizeObserver, so Recharts'
 * ResponsiveContainer measures 0x0 and renders nothing — every chart test would
 * assert against an empty SVG. ResponsiveContainer reads getBoundingClientRect()
 * once on mount and then listens to ResizeObserver, so we stub BOTH: a fixed box
 * and an observer that reports that box immediately on observe().
 */
const CHART_W = 640;
const CHART_H = 320;

class ResizeObserverStub {
  constructor(private readonly callback: ResizeObserverCallback) {}

  observe(target: Element) {
    this.callback(
      [
        {
          target,
          contentRect: { width: CHART_W, height: CHART_H } as DOMRectReadOnly,
        } as ResizeObserverEntry,
      ],
      this as unknown as ResizeObserver,
    );
  }

  unobserve() {}
  disconnect() {}
}

globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;

Element.prototype.getBoundingClientRect = function getBoundingClientRect(): DOMRect {
  return {
    width: CHART_W,
    height: CHART_H,
    top: 0,
    left: 0,
    right: CHART_W,
    bottom: CHART_H,
    x: 0,
    y: 0,
    toJSON: () => ({}),
  } as DOMRect;
};

Object.defineProperty(HTMLElement.prototype, "offsetWidth", {
  configurable: true,
  value: CHART_W,
});
Object.defineProperty(HTMLElement.prototype, "offsetHeight", {
  configurable: true,
  value: CHART_H,
});

// Recharts animations rely on rAF; keep them synchronous and deterministic.
globalThis.requestAnimationFrame = ((cb: FrameRequestCallback) => {
  cb(0);
  return 0;
}) as typeof globalThis.requestAnimationFrame;
globalThis.cancelAnimationFrame = (() => {}) as typeof globalThis.cancelAnimationFrame;

vi.stubGlobal("scrollTo", vi.fn());
Element.prototype.scrollIntoView = vi.fn();

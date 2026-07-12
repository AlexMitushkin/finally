/**
 * End-to-end flash test: an SSE tick arrives -> the watchlist price cell gets
 * the flash class -> it clears after 500ms so the CSS transition fades it out.
 *
 * This is the DOM-level counterpart to usePriceFlash.test.tsx, and it proves the
 * whole chain (EventSource -> provider -> row -> class) is wired up.
 */

import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WatchlistPanel } from "./WatchlistPanel";
import { FLASH_MS } from "@/hooks/usePriceFlash";
import { mockFetch, renderApp } from "@/test/harness";

class DrivableEventSource {
  static instances: DrivableEventSource[] = [];
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;

  readyState = DrivableEventSource.CONNECTING;
  onopen: (() => void) | null = null;
  onmessage: ((e: MessageEvent<string>) => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(public url: string) {
    DrivableEventSource.instances.push(this);
  }

  close() {
    this.readyState = DrivableEventSource.CLOSED;
  }

  tick(ticker: string, price: number) {
    this.readyState = DrivableEventSource.OPEN;
    this.onmessage?.(
      new MessageEvent("message", {
        data: JSON.stringify({
          [ticker]: {
            ticker,
            price,
            previous_price: price,
            timestamp: Date.now() / 1000,
            change: 0,
            change_percent: 0,
            direction: "flat",
          },
        }),
      }),
    );
  }
}

const stream = () => DrivableEventSource.instances[0]!;

beforeEach(() => {
  DrivableEventSource.instances = [];
  vi.stubGlobal("EventSource", DrivableEventSource);
  mockFetch();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("price flash in the watchlist", () => {
  it("flashes GREEN on an uptick and clears after the fade window", async () => {
    renderApp(<WatchlistPanel />);
    await screen.findByText("AAPL");

    const cell = () => screen.getByTestId("price-AAPL");

    // Baseline tick: establishes the price, no flash.
    act(() => stream().tick("AAPL", 190));
    await waitFor(() => expect(cell()).toHaveTextContent("190.00"));
    expect(cell()).not.toHaveClass("flash-up");

    // Uptick.
    act(() => stream().tick("AAPL", 191.25));
    await waitFor(() => expect(cell()).toHaveClass("flash-up"));
    expect(cell()).not.toHaveClass("flash-down");
    expect(cell()).toHaveTextContent("191.25");

    // The class is removed after ~500ms; the CSS transition does the fade.
    await waitFor(() => expect(cell()).not.toHaveClass("flash-up"), {
      timeout: FLASH_MS + 500,
    });
  });

  it("flashes RED on a downtick", async () => {
    renderApp(<WatchlistPanel />);
    await screen.findByText("AAPL");

    const cell = () => screen.getByTestId("price-AAPL");

    act(() => stream().tick("AAPL", 190));
    await waitFor(() => expect(cell()).toHaveTextContent("190.00"));

    act(() => stream().tick("AAPL", 188.4));
    await waitFor(() => expect(cell()).toHaveClass("flash-down"));
    expect(cell()).not.toHaveClass("flash-up");
  });

  it("always carries the flash-cell transition class, flashing or not", async () => {
    renderApp(<WatchlistPanel />);
    await screen.findByText("AAPL");
    // The base class owns the 500ms transition; removing flash-up/down animates
    // the fade rather than snapping.
    expect(screen.getByTestId("price-AAPL")).toHaveClass("flash-cell");
  });
});

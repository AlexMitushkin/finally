import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  MAX_POINTS,
  MarketDataProvider,
  appendCapped,
  parsePriceEvent,
  useMarketData,
} from "./useMarketData";

// ---------------------------------------------------------------------------
// A controllable EventSource stand-in. jsdom has no SSE, so we drive the
// connection lifecycle by hand and assert the hook's state transitions.
// ---------------------------------------------------------------------------
class MockEventSource {
  static instances: MockEventSource[] = [];
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;

  url: string;
  readyState = MockEventSource.CONNECTING;
  onopen: (() => void) | null = null;
  onmessage: ((e: MessageEvent<string>) => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;

  constructor(url: string) {
    this.url = url;
    MockEventSource.instances.push(this);
  }

  close() {
    this.closed = true;
    this.readyState = MockEventSource.CLOSED;
  }

  /* test drivers */
  emitOpen() {
    this.readyState = MockEventSource.OPEN;
    this.onopen?.();
  }

  emitMessage(data: unknown) {
    const payload = typeof data === "string" ? data : JSON.stringify(data);
    this.onmessage?.(new MessageEvent("message", { data: payload }));
  }

  /** Transport dropped. readyState CONNECTING => EventSource is retrying. */
  emitRetryingError() {
    this.readyState = MockEventSource.CONNECTING;
    this.onerror?.();
  }

  /** Connection given up on. readyState CLOSED => dead. */
  emitFatalError() {
    this.readyState = MockEventSource.CLOSED;
    this.onerror?.();
  }
}

function Probe() {
  const { prices, history, status, updates } = useMarketData();
  return (
    <div>
      <span data-testid="status">{status}</span>
      <span data-testid="updates">{updates}</span>
      <span data-testid="aapl-price">{prices.AAPL?.price ?? "none"}</span>
      <span data-testid="aapl-points">{history.AAPL?.length ?? 0}</span>
    </div>
  );
}

function renderProvider() {
  return render(
    <MarketDataProvider>
      <Probe />
    </MarketDataProvider>,
  );
}

const source = () => MockEventSource.instances[0]!;

beforeEach(() => {
  MockEventSource.instances = [];
  vi.stubGlobal("EventSource", MockEventSource);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

// ---------------------------------------------------------------------------

describe("parsePriceEvent", () => {
  it("parses the ticker-keyed SSE payload from the contract", () => {
    const raw = JSON.stringify({
      AAPL: {
        ticker: "AAPL",
        price: 193.4,
        previous_price: 193.1,
        timestamp: 1_752_316_800.5,
        change: 0.3,
        change_percent: 0.155,
        direction: "up",
      },
    });

    const map = parsePriceEvent(raw);
    expect(map?.AAPL).toEqual({
      ticker: "AAPL",
      price: 193.4,
      previous_price: 193.1,
      timestamp: 1_752_316_800.5,
      change: 0.3,
      change_percent: 0.155,
      direction: "up",
    });
  });

  it("returns null on malformed JSON instead of throwing", () => {
    expect(parsePriceEvent("{not json")).toBeNull();
    expect(parsePriceEvent("[1,2,3]")).toBeNull();
    expect(parsePriceEvent("null")).toBeNull();
  });

  it("drops entries with no usable price but keeps the good ones", () => {
    const map = parsePriceEvent(
      JSON.stringify({
        AAPL: { ticker: "AAPL", price: 100 },
        BAD: { ticker: "BAD", price: "not-a-number" },
        ALSOBAD: null,
      }),
    );
    expect(Object.keys(map ?? {})).toEqual(["AAPL"]);
    // Missing optional fields get safe defaults.
    expect(map?.AAPL?.direction).toBe("flat");
    expect(map?.AAPL?.previous_price).toBe(100);
  });
});

describe("appendCapped", () => {
  it("appends to an empty buffer", () => {
    expect(appendCapped(undefined, { t: 1, p: 10 })).toEqual([{ t: 1, p: 10 }]);
  });

  it("caps the buffer and drops the OLDEST point", () => {
    const full = Array.from({ length: 4 }, (_, i) => ({ t: i, p: i }));
    const next = appendCapped(full, { t: 99, p: 99 }, 4);
    expect(next).toHaveLength(4);
    expect(next[0]).toEqual({ t: 1, p: 1 }); // t:0 evicted
    expect(next[3]).toEqual({ t: 99, p: 99 });
  });
});

describe("MarketDataProvider", () => {
  it("opens exactly ONE EventSource for the whole app", () => {
    renderProvider();
    expect(MockEventSource.instances).toHaveLength(1);
    expect(source().url).toContain("/api/stream/prices");
  });

  it("starts connecting, then reports open", () => {
    renderProvider();
    expect(screen.getByTestId("status")).toHaveTextContent("connecting");

    act(() => source().emitOpen());
    expect(screen.getByTestId("status")).toHaveTextContent("open");
  });

  it("reports 'connecting' while EventSource is retrying (yellow dot)", () => {
    renderProvider();
    act(() => source().emitOpen());
    act(() => source().emitRetryingError());
    expect(screen.getByTestId("status")).toHaveTextContent("connecting");
  });

  it("reports 'error' once the connection is CLOSED (red dot)", () => {
    renderProvider();
    act(() => source().emitOpen());
    act(() => source().emitFatalError());
    expect(screen.getByTestId("status")).toHaveTextContent("error");
  });

  it("stores prices and accumulates sparkline history from the stream", () => {
    renderProvider();
    act(() => source().emitOpen());

    act(() =>
      source().emitMessage({
        AAPL: { ticker: "AAPL", price: 190, timestamp: 1, direction: "up" },
      }),
    );
    act(() =>
      source().emitMessage({
        AAPL: { ticker: "AAPL", price: 191, timestamp: 2, direction: "up" },
      }),
    );

    expect(screen.getByTestId("aapl-price")).toHaveTextContent("191");
    expect(screen.getByTestId("aapl-points")).toHaveTextContent("2");
    expect(screen.getByTestId("updates")).toHaveTextContent("2");
  });

  it(`caps sparkline history at ${MAX_POINTS} points per ticker`, () => {
    renderProvider();
    act(() => source().emitOpen());

    act(() => {
      for (let i = 0; i < MAX_POINTS + 25; i++) {
        source().emitMessage({
          AAPL: { ticker: "AAPL", price: 100 + i, timestamp: i, direction: "up" },
        });
      }
    });

    expect(screen.getByTestId("aapl-points")).toHaveTextContent(String(MAX_POINTS));
  });

  it("treats a message as proof of life even without an onopen", () => {
    renderProvider();
    act(() =>
      source().emitMessage({ AAPL: { ticker: "AAPL", price: 190, timestamp: 1 } }),
    );
    expect(screen.getByTestId("status")).toHaveTextContent("open");
  });

  it("ignores a malformed frame without crashing or bumping the counter", () => {
    renderProvider();
    act(() => source().emitOpen());
    act(() => source().emitMessage("{{{garbage"));

    expect(screen.getByTestId("status")).toHaveTextContent("open");
    expect(screen.getByTestId("updates")).toHaveTextContent("0");
  });

  it("closes the connection on unmount (no leaked EventSource)", () => {
    const { unmount } = renderProvider();
    unmount();
    expect(source().closed).toBe(true);
  });
});

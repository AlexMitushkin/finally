import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WatchlistPanel } from "./WatchlistPanel";
import {
  installSilentEventSource,
  jsonResponse,
  mockFetch,
  renderApp,
  sampleWatchlist,
} from "@/test/harness";

beforeEach(() => {
  installSilentEventSource();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("WatchlistPanel", () => {
  it("renders the watched tickers with price and change", async () => {
    mockFetch();
    renderApp(<WatchlistPanel />);

    expect(await screen.findByText("AAPL")).toBeInTheDocument();
    expect(screen.getByText("TSLA")).toBeInTheDocument();

    // Chg % is the DAILY change — live price against the session open — not the
    // SSE tick-over-tick value (which for AAPL is a meaningless +0.15%).
    const aapl = screen.getByTestId("watchlist-row-AAPL");
    expect(within(aapl).getByText("193.40")).toBeInTheDocument();
    expect(within(aapl).getByText("+1.79%")).toBeInTheDocument(); // 193.40 vs open 190.00

    // The loss carries a sign and a ▼ glyph, not just a red hue.
    const tsla = screen.getByTestId("watchlist-row-TSLA");
    expect(within(tsla).getByText("-4.00%")).toBeInTheDocument(); // 240.00 vs open 250.00
    expect(within(tsla).getByText("▼")).toBeInTheDocument();
  });

  it("falls back to the since-load buffer when the ticker has no session open yet", async () => {
    mockFetch({
      watchlist: [{ ...sampleWatchlist[0]!, open_price: null, change_percent: 0.155 }],
    });
    renderApp(<WatchlistPanel />);

    const aapl = await screen.findByTestId("watchlist-row-AAPL");
    // No open and no SSE buffer in this render -> the server's value, not a blank.
    expect(within(aapl).getByText("+0.15%")).toBeInTheDocument();
  });

  it("shows an empty state rather than crashing when the backend is absent", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
    );
    renderApp(<WatchlistPanel />);

    expect(
      await screen.findByText(/No tickers watched\. Add one below\./i),
    ).toBeInTheDocument();
  });

  it("adds a ticker and appends it to the list", async () => {
    const user = userEvent.setup();
    const fetchMock = mockFetch();

    // POST /api/watchlist -> 201 with the new item.
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/api/portfolio/history")) return jsonResponse({ snapshots: [] });
      if (url.includes("/api/portfolio")) return jsonResponse({ positions: [] }, 200);
      if (url.includes("/api/watchlist") && method === "POST") {
        return jsonResponse(
          {
            ticker: "PYPL",
            price: null,
            previous_price: null,
            change: null,
            change_percent: null,
            direction: null,
            added_at: "2026-07-12T10:05:00Z",
          },
          201,
        );
      }
      if (url.includes("/api/watchlist")) {
        return jsonResponse({ watchlist: sampleWatchlist });
      }
      return jsonResponse({ detail: "Not Found" }, 404);
    });

    renderApp(<WatchlistPanel />);
    await screen.findByText("AAPL");

    await user.type(screen.getByLabelText("Add ticker"), "pypl");
    await user.click(screen.getByRole("button", { name: "Add" }));

    expect(await screen.findByText("PYPL")).toBeInTheDocument();

    // The ticker is uppercased at the boundary (CONTRACTS §7).
    const postCall = fetchMock.mock.calls.find(
      ([, init]) => (init as RequestInit | undefined)?.method === "POST",
    );
    expect(String((postCall?.[1] as RequestInit).body)).toContain('"PYPL"');
  });

  it("surfaces the backend's error message when an add is rejected", async () => {
    const user = userEvent.setup();
    const fetchMock = mockFetch();

    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/api/portfolio/history")) return jsonResponse({ snapshots: [] });
      if (url.includes("/api/portfolio")) return jsonResponse({ positions: [] });
      if (url.includes("/api/watchlist") && method === "POST") {
        return jsonResponse({ detail: "Ticker 'ZZZZ' is already in your watchlist." }, 400);
      }
      if (url.includes("/api/watchlist")) {
        return jsonResponse({ watchlist: sampleWatchlist });
      }
      return jsonResponse({ detail: "Not Found" }, 404);
    });

    renderApp(<WatchlistPanel />);
    await screen.findByText("AAPL");

    await user.type(screen.getByLabelText("Add ticker"), "ZZZZ");
    await user.click(screen.getByRole("button", { name: "Add" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Ticker 'ZZZZ' is already in your watchlist.",
    );
  });

  it("removes a ticker from the list", async () => {
    const user = userEvent.setup();
    const fetchMock = mockFetch();

    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/api/portfolio/history")) return jsonResponse({ snapshots: [] });
      if (url.includes("/api/portfolio")) return jsonResponse({ positions: [] });
      if (url.includes("/api/watchlist") && method === "DELETE") {
        return jsonResponse(null, 204);
      }
      if (url.includes("/api/watchlist")) {
        return jsonResponse({ watchlist: sampleWatchlist });
      }
      return jsonResponse({ detail: "Not Found" }, 404);
    });

    renderApp(<WatchlistPanel />);
    await screen.findByText("TSLA");

    await user.click(screen.getByRole("button", { name: "Remove TSLA" }));

    await waitFor(() => {
      expect(screen.queryByText("TSLA")).not.toBeInTheDocument();
    });
    expect(screen.getByText("AAPL")).toBeInTheDocument();
  });

  it("surfaces a 400 when removing a ticker that has an open position", async () => {
    const user = userEvent.setup();
    const fetchMock = mockFetch();

    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/api/portfolio/history")) return jsonResponse({ snapshots: [] });
      if (url.includes("/api/portfolio")) return jsonResponse({ positions: [] });
      if (url.includes("/api/watchlist") && method === "DELETE") {
        return jsonResponse({ detail: "Cannot remove AAPL — you hold 10 shares." }, 400);
      }
      if (url.includes("/api/watchlist")) {
        return jsonResponse({ watchlist: sampleWatchlist });
      }
      return jsonResponse({ detail: "Not Found" }, 404);
    });

    renderApp(<WatchlistPanel />);
    await screen.findByText("AAPL");

    await user.click(screen.getByRole("button", { name: "Remove AAPL" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Cannot remove AAPL — you hold 10 shares.",
    );
    // The row stays: the removal did not happen.
    expect(screen.getByText("AAPL")).toBeInTheDocument();
  });

  it("selects a ticker when its row is clicked", async () => {
    const user = userEvent.setup();
    mockFetch();
    renderApp(<WatchlistPanel />);

    await screen.findByText("TSLA");
    await user.click(screen.getByTestId("watchlist-row-TSLA"));

    await waitFor(() => {
      expect(screen.getByTestId("watchlist-row-TSLA")).toHaveAttribute("data-selected");
    });
  });
});

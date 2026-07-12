import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TradeBar } from "./TradeBar";
import {
  installSilentEventSource,
  jsonResponse,
  mockFetch,
  renderApp,
  samplePortfolio,
} from "@/test/harness";

beforeEach(() => {
  installSilentEventSource();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function mockTrade(result: () => Response | Promise<Response>) {
  const fetchMock = mockFetch();
  fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (url.includes("/api/portfolio/trade") && method === "POST") return result();
    if (url.includes("/api/portfolio/history")) return jsonResponse({ snapshots: [] });
    if (url.includes("/api/portfolio")) return jsonResponse(samplePortfolio);
    if (url.includes("/api/watchlist")) return jsonResponse({ watchlist: [] });
    return jsonResponse({ detail: "Not Found" }, 404);
  });
  return fetchMock;
}

describe("TradeBar", () => {
  it("executes a buy with no confirmation dialog and confirms inline", async () => {
    const user = userEvent.setup();
    const fetchMock = mockTrade(() =>
      jsonResponse({
        trade: {
          id: "t1",
          ticker: "AAPL",
          side: "buy",
          quantity: 3,
          price: 193.4,
          executed_at: "2026-07-12T10:00:00Z",
        },
        portfolio: samplePortfolio,
      }),
    );

    renderApp(<TradeBar />);

    await user.type(screen.getByLabelText("Ticker"), "aapl");
    await user.type(screen.getByLabelText("Quantity"), "3");
    await user.click(screen.getByRole("button", { name: "Buy" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Bought 3 AAPL");

    const call = fetchMock.mock.calls.find(([url]) =>
      String(url).includes("/api/portfolio/trade"),
    );
    const body = JSON.parse(String((call?.[1] as RequestInit).body)) as Record<
      string,
      unknown
    >;
    // Ticker normalized to uppercase at the boundary.
    expect(body).toEqual({ ticker: "AAPL", side: "buy", quantity: 3 });
  });

  it("sends side=sell when Sell is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = mockTrade(() =>
      jsonResponse({
        trade: {
          id: "t2",
          ticker: "TSLA",
          side: "sell",
          quantity: 2,
          price: 240,
          executed_at: "2026-07-12T10:00:00Z",
        },
        portfolio: samplePortfolio,
      }),
    );

    renderApp(<TradeBar />);
    await user.type(screen.getByLabelText("Ticker"), "TSLA");
    await user.type(screen.getByLabelText("Quantity"), "2");
    await user.click(screen.getByRole("button", { name: "Sell" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Sold 2 TSLA");

    const call = fetchMock.mock.calls.find(([url]) =>
      String(url).includes("/api/portfolio/trade"),
    );
    const body = JSON.parse(String((call?.[1] as RequestInit).body)) as Record<
      string,
      unknown
    >;
    expect(body.side).toBe("sell");
  });

  it("supports fractional share quantities", async () => {
    const user = userEvent.setup();
    const fetchMock = mockTrade(() =>
      jsonResponse({
        trade: {
          id: "t3",
          ticker: "AAPL",
          side: "buy",
          quantity: 0.5,
          price: 193.4,
          executed_at: "2026-07-12T10:00:00Z",
        },
        portfolio: samplePortfolio,
      }),
    );

    renderApp(<TradeBar />);
    await user.type(screen.getByLabelText("Ticker"), "AAPL");
    await user.type(screen.getByLabelText("Quantity"), "0.5");
    await user.click(screen.getByRole("button", { name: "Buy" }));

    await screen.findByRole("status");
    const call = fetchMock.mock.calls.find(([url]) =>
      String(url).includes("/api/portfolio/trade"),
    );
    const body = JSON.parse(String((call?.[1] as RequestInit).body)) as Record<
      string,
      unknown
    >;
    expect(body.quantity).toBe(0.5);
  });

  it("surfaces the backend's insufficient-cash message verbatim", async () => {
    const user = userEvent.setup();
    mockTrade(() =>
      jsonResponse(
        { detail: "Insufficient cash: need $1,934.00, have $500.00." },
        400,
      ),
    );

    renderApp(<TradeBar />);
    await user.type(screen.getByLabelText("Ticker"), "AAPL");
    await user.type(screen.getByLabelText("Quantity"), "10");
    await user.click(screen.getByRole("button", { name: "Buy" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Insufficient cash: need $1,934.00, have $500.00.",
    );
  });

  it("surfaces the backend's insufficient-shares message on an oversell", async () => {
    const user = userEvent.setup();
    mockTrade(() =>
      jsonResponse({ detail: "Insufficient shares: tried to sell 10 AAPL, hold 3." }, 400),
    );

    renderApp(<TradeBar />);
    await user.type(screen.getByLabelText("Ticker"), "AAPL");
    await user.type(screen.getByLabelText("Quantity"), "10");
    await user.click(screen.getByRole("button", { name: "Sell" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Insufficient shares: tried to sell 10 AAPL, hold 3.",
    );
  });

  it("rejects a non-positive quantity client-side without calling the API", async () => {
    const user = userEvent.setup();
    const fetchMock = mockTrade(() => jsonResponse({}, 200));

    renderApp(<TradeBar />);
    await user.type(screen.getByLabelText("Ticker"), "AAPL");
    await user.click(screen.getByRole("button", { name: "Buy" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Quantity must be greater than zero.",
    );
    expect(
      fetchMock.mock.calls.some(([url]) => String(url).includes("/trade")),
    ).toBe(false);
  });

  it("requires a ticker", async () => {
    const user = userEvent.setup();
    mockTrade(() => jsonResponse({}, 200));

    renderApp(<TradeBar />);
    await user.type(screen.getByLabelText("Quantity"), "5");
    await user.click(screen.getByRole("button", { name: "Buy" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a ticker.");
  });
});

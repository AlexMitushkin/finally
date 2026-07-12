import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ChatPanel } from "./ChatPanel";
import {
  installSilentEventSource,
  jsonResponse,
  mockFetch,
  renderApp,
} from "@/test/harness";

beforeEach(() => {
  installSilentEventSource();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/** Route the chat endpoints on top of the default mock backend. */
function mockChat(handlers: {
  history?: () => Response | Promise<Response>;
  send?: () => Response | Promise<Response>;
}) {
  const fetchMock = mockFetch();
  fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";

    if (url.includes("/api/chat/history")) {
      return handlers.history ? handlers.history() : jsonResponse({ messages: [] });
    }
    if (url.includes("/api/chat") && method === "POST") {
      return handlers.send
        ? handlers.send()
        : jsonResponse({ detail: "Not Found" }, 404);
    }
    if (url.includes("/api/portfolio/history")) return jsonResponse({ snapshots: [] });
    if (url.includes("/api/portfolio")) {
      return jsonResponse({
        cash_balance: 10000,
        positions: [],
        positions_value: 0,
        total_value: 10000,
        total_unrealized_pnl: 0,
        total_unrealized_pnl_percent: 0,
        starting_cash: 10000,
      });
    }
    if (url.includes("/api/watchlist")) return jsonResponse({ watchlist: [] });
    return jsonResponse({ detail: "Not Found" }, 404);
  });
  return fetchMock;
}

const noop = () => {};

describe("ChatPanel", () => {
  it("shows the empty state with suggestions before any conversation", async () => {
    mockChat({});
    renderApp(<ChatPanel onCollapse={noop} />);

    expect(
      await screen.findByText(/Ask FinAlly to analyze your portfolio/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "How is my portfolio doing?" }),
    ).toBeInTheDocument();
  });

  it("restores the conversation from GET /api/chat/history on mount", async () => {
    mockChat({
      history: () =>
        jsonResponse({
          messages: [
            {
              id: "1",
              role: "user",
              content: "buy me 5 shares of nvidia",
              actions: null,
              created_at: "2026-07-12T10:00:00Z",
            },
            {
              id: "2",
              role: "assistant",
              content: "Bought 5 NVDA at $131.20.",
              actions: {
                trades: [
                  {
                    ticker: "NVDA",
                    side: "buy",
                    quantity: 5,
                    status: "executed",
                    price: 131.2,
                    error: null,
                  },
                ],
                watchlist_changes: [],
              },
              created_at: "2026-07-12T10:00:01Z",
            },
          ],
        }),
    });

    renderApp(<ChatPanel onCollapse={noop} />);

    expect(await screen.findByText("buy me 5 shares of nvidia")).toBeInTheDocument();
    expect(screen.getByText("Bought 5 NVDA at $131.20.")).toBeInTheDocument();
    // The restored assistant turn keeps its action chips.
    expect(screen.getAllByTestId("action-chip")).toHaveLength(1);
  });

  it("sends a message, shows the loading indicator, then renders the reply", async () => {
    const user = userEvent.setup();

    let resolveSend: (r: Response) => void = () => {};
    const pending = new Promise<Response>((resolve) => {
      resolveSend = resolve;
    });

    mockChat({ send: () => pending });
    renderApp(<ChatPanel onCollapse={noop} />);
    await screen.findByLabelText("Message FinAlly");

    await user.type(screen.getByLabelText("Message FinAlly"), "how am I doing?");
    await user.click(screen.getByRole("button", { name: "Send" }));

    // The user's message appears immediately, and the assistant is "thinking".
    expect(await screen.findByTestId("chat-user")).toHaveTextContent("how am I doing?");
    expect(screen.getByTestId("chat-loading")).toBeInTheDocument();

    resolveSend(
      jsonResponse({
        message: "You are up 1.7% on the day.",
        actions: { trades: [], watchlist_changes: [] },
        created_at: "2026-07-12T10:00:02Z",
      }),
    );

    expect(await screen.findByText("You are up 1.7% on the day.")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByTestId("chat-loading")).not.toBeInTheDocument(),
    );
  });

  it("renders executed trades and watchlist changes as inline chips", async () => {
    const user = userEvent.setup();

    mockChat({
      send: () =>
        jsonResponse({
          message: "Done.",
          actions: {
            trades: [
              {
                ticker: "NVDA",
                side: "buy",
                quantity: 5,
                status: "executed",
                price: 131.2,
                error: null,
              },
            ],
            watchlist_changes: [
              { ticker: "PYPL", action: "add", status: "executed", error: null },
            ],
          },
          created_at: "2026-07-12T10:00:02Z",
        }),
    });

    renderApp(<ChatPanel onCollapse={noop} />);
    await screen.findByLabelText("Message FinAlly");

    await user.type(screen.getByLabelText("Message FinAlly"), "buy 5 nvda and watch pypl");
    await user.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(screen.getAllByTestId("action-chip")).toHaveLength(2));
    expect(screen.getByText("NVDA")).toBeInTheDocument();
    expect(screen.getByText("@ $131.20")).toBeInTheDocument();
    expect(screen.getByText("PYPL")).toBeInTheDocument();
    expect(screen.getByText("Watch")).toBeInTheDocument();
  });

  it("renders a FAILED trade as a chip, not as an app error (it is a 200)", async () => {
    const user = userEvent.setup();

    mockChat({
      send: () =>
        jsonResponse({
          message: "You don't have enough cash for that.",
          actions: {
            trades: [
              {
                ticker: "NVDA",
                side: "buy",
                quantity: 500,
                status: "failed",
                price: null,
                error: "Insufficient cash: need $65,600.00, have $8,234.50.",
              },
            ],
            watchlist_changes: [],
          },
          created_at: "2026-07-12T10:00:02Z",
        }),
    });

    renderApp(<ChatPanel onCollapse={noop} />);
    await screen.findByLabelText("Message FinAlly");

    await user.type(screen.getByLabelText("Message FinAlly"), "buy 500 nvda");
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(
      await screen.findByText("You don't have enough cash for that."),
    ).toBeInTheDocument();
    const chip = await screen.findByTestId("action-chip");
    expect(chip).toHaveTextContent("failed");
    expect(chip).toHaveAttribute(
      "title",
      "Insufficient cash: need $65,600.00, have $8,234.50.",
    );
    // A failed trade is NOT an app-level error banner.
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("degrades gracefully when the chat endpoint does not exist yet (404)", async () => {
    const user = userEvent.setup();
    mockChat({ send: () => jsonResponse({ detail: "Not Found" }, 404) });

    renderApp(<ChatPanel onCollapse={noop} />);
    await screen.findByLabelText("Message FinAlly");

    await user.type(screen.getByLabelText("Message FinAlly"), "hello");
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /not available in this build yet/i,
    );
  });

  it("surfaces a 503 when the LLM provider is down", async () => {
    const user = userEvent.setup();
    mockChat({
      send: () =>
        jsonResponse({ detail: "AI assistant unavailable: provider timeout" }, 503),
    });

    renderApp(<ChatPanel onCollapse={noop} />);
    await screen.findByLabelText("Message FinAlly");

    await user.type(screen.getByLabelText("Message FinAlly"), "hello");
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "AI assistant unavailable: provider timeout",
    );
  });

  it("starts empty and stays silent when chat history 404s", async () => {
    mockChat({ history: () => jsonResponse({ detail: "Not Found" }, 404) });
    renderApp(<ChatPanel onCollapse={noop} />);

    // No error shouting on mount — the panel just has no conversation yet.
    expect(
      await screen.findByText(/Ask FinAlly to analyze your portfolio/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

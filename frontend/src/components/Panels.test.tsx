/**
 * Rendering tests for the presentational panels: header, positions table,
 * heatmap, P&L chart and sparkline. Each is checked with real data AND with the
 * empty state, because the empty state is what the user sees on a cold start.
 */

import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Header, ConnectionDot } from "./Header";
import { PnlChart, buildPnlSeries } from "./PnlChart";
import { PortfolioHeatmap, buildTiles } from "./PortfolioHeatmap";
import { PositionsTable } from "./PositionsTable";
import { Sparkline, buildSparklinePath } from "./Sparkline";
import {
  installSilentEventSource,
  mockFetch,
  renderApp,
  samplePortfolio,
  sampleSnapshots,
} from "@/test/harness";
import { EMPTY_PORTFOLIO, computeLivePortfolio } from "@/lib/portfolio";

const live = computeLivePortfolio(samplePortfolio, {});

beforeEach(() => {
  installSilentEventSource();
  mockFetch();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Header", () => {
  it("renders the hero value, cash and unrealized P&L", () => {
    renderApp(<Header portfolio={live} />);

    // total = 8234.50 cash + 2894 positions
    expect(screen.getByText("$11,128.50")).toBeInTheDocument();
    expect(screen.getByText("$8,234.50")).toBeInTheDocument();
    // Total return vs $10,000 starting cash.
    expect(screen.getByText(/\+\$1,128\.50/)).toBeInTheDocument();
  });

  it("renders sanely with an empty portfolio (backend absent)", () => {
    renderApp(<Header portfolio={EMPTY_PORTFOLIO} />);
    expect(screen.getAllByText("$0.00").length).toBeGreaterThan(0);
    expect(screen.getByText("FinAlly")).toBeInTheDocument();
  });
});

describe("ConnectionDot", () => {
  it.each([
    ["open", "Live"],
    ["connecting", "Reconnecting"],
    ["error", "Disconnected"],
  ] as const)("renders %s as '%s' with a text label, not color alone", (status, label) => {
    render(<ConnectionDot status={status} />);
    const dot = screen.getByTestId("connection-status");
    expect(dot).toHaveAttribute("data-status", status);
    expect(within(dot).getByText(label)).toBeInTheDocument();
  });
});

describe("PositionsTable", () => {
  it("renders a row per position with qty, avg cost, price and P&L", () => {
    renderApp(<PositionsTable portfolio={live} />);

    const aapl = screen.getByTestId("position-row-AAPL");
    expect(within(aapl).getByText("10")).toBeInTheDocument();
    expect(within(aapl).getByText("190.12")).toBeInTheDocument();
    expect(within(aapl).getByText("193.40")).toBeInTheDocument();
    expect(within(aapl).getByText("+$32.80")).toBeInTheDocument();
    expect(within(aapl).getByText("+1.73%")).toBeInTheDocument();

    const tsla = screen.getByTestId("position-row-TSLA");
    expect(within(tsla).getByText("-$40.00")).toBeInTheDocument();
    expect(within(tsla).getByText("-4.00%")).toBeInTheDocument();
  });

  it("shows an empty state with no positions", () => {
    renderApp(<PositionsTable portfolio={EMPTY_PORTFOLIO} />);
    expect(screen.getByText(/No open positions/i)).toBeInTheDocument();
  });
});

describe("PortfolioHeatmap", () => {
  it("builds one tile per position, sized by market value", () => {
    const tiles = buildTiles(live.positions);
    expect(tiles).toHaveLength(2);
    expect(tiles[0]).toMatchObject({ name: "AAPL", size: 1934 });
    expect(tiles[1]).toMatchObject({ name: "TSLA", size: 960 });
    // Weights are the tile areas, and they sum to the whole.
    expect(tiles.reduce((s, t) => s + t.weight, 0)).toBeCloseTo(1);
  });

  it("drops positions with no market value rather than drawing a zero-area tile", () => {
    const empty = computeLivePortfolio(
      {
        ...samplePortfolio,
        positions: [
          {
            ticker: "ZERO",
            quantity: 0,
            avg_cost: 0,
            current_price: 0,
            market_value: 0,
            unrealized_pnl: 0,
            unrealized_pnl_percent: 0,
          },
        ],
      },
      {},
    );
    expect(buildTiles(empty.positions)).toHaveLength(0);
  });

  it("renders the treemap and its scale legend with positions", () => {
    const { container } = renderApp(<PortfolioHeatmap portfolio={live} />);
    expect(screen.getByLabelText("Portfolio heatmap")).toBeInTheDocument();
    expect(container.querySelector("svg")).toBeInTheDocument();
    // The continuous color scale must ship a legend.
    expect(screen.getByText("+8%")).toBeInTheDocument();
    expect(screen.getByText("−8%")).toBeInTheDocument();
  });

  it("shows an empty state (not a broken chart) with no positions", () => {
    renderApp(<PortfolioHeatmap portfolio={EMPTY_PORTFOLIO} />);
    expect(screen.getByText(/No open positions/i)).toBeInTheDocument();
  });
});

describe("PnlChart", () => {
  it("builds a series from snapshots, oldest first, with the live value last", () => {
    const series = buildPnlSeries(sampleSnapshots, 11500);
    expect(series).toHaveLength(4);
    expect(series[0]?.value).toBe(10000);
    expect(series[3]?.value).toBe(11500);
    expect(series[3]?.label).toBe("now");
    // Strictly increasing in time.
    for (let i = 1; i < series.length; i++) {
      expect(series[i]!.t).toBeGreaterThanOrEqual(series[i - 1]!.t);
    }
  });

  it("sorts out-of-order snapshots and drops unparseable timestamps", () => {
    const series = buildPnlSeries(
      [
        { total_value: 3, recorded_at: "2026-07-12T10:02:00Z" },
        { total_value: 1, recorded_at: "2026-07-12T10:00:00Z" },
        { total_value: 2, recorded_at: "not-a-date" },
      ],
      null,
    );
    expect(series.map((s) => s.value)).toEqual([1, 3]);
  });

  it("renders the chart when there are snapshots", () => {
    const { container } = renderApp(
      <PnlChart snapshots={sampleSnapshots} portfolio={live} />,
    );
    expect(screen.getByLabelText("Portfolio value over time")).toBeInTheDocument();
    expect(container.querySelector("svg")).toBeInTheDocument();
  });

  it("shows an empty state with no snapshots", () => {
    renderApp(<PnlChart snapshots={[]} portfolio={EMPTY_PORTFOLIO} />);
    expect(screen.getByText(/No snapshots yet/i)).toBeInTheDocument();
  });
});

describe("Sparkline", () => {
  it("maps points to a path across the full width", () => {
    const path = buildSparklinePath(
      [
        { t: 1, p: 10 },
        { t: 2, p: 20 },
        { t: 3, p: 15 },
      ],
      100,
      20,
    );
    expect(path.startsWith("M0.00,")).toBe(true);
    expect(path).toContain("L100.00,");
  });

  it("does not divide by zero on a perfectly flat series", () => {
    const path = buildSparklinePath(
      [
        { t: 1, p: 10 },
        { t: 2, p: 10 },
      ],
      100,
      20,
    );
    expect(path).not.toContain("NaN");
    // A flat line sits on the centre.
    expect(path).toBe("M0.00,10.00 L100.00,10.00");
  });

  it("renders a placeholder rather than a broken path with too few points", () => {
    const { container } = render(<Sparkline points={[{ t: 1, p: 10 }]} />);
    expect(container.querySelector("path")).toBeNull();
    expect(container.querySelector("line")).toBeInTheDocument();
  });

  it("renders a path once it has enough points", () => {
    const { container } = render(
      <Sparkline
        points={[
          { t: 1, p: 10 },
          { t: 2, p: 12 },
        ]}
      />,
    );
    expect(container.querySelector("path")).toBeInTheDocument();
  });
});

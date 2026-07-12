"use client";

/**
 * The watchlist: symbol, live price (flashing), change %, sparkline.
 * Clicking a row selects that ticker for the main chart.
 */

import { useState, type FormEvent } from "react";
import { Sparkline } from "@/components/Sparkline";
import { useMarketData } from "@/hooks/useMarketData";
import { usePriceFlash, flashClass } from "@/hooks/usePriceFlash";
import { useTradingData } from "@/hooks/useTradingData";
import { ApiError } from "@/lib/api";
import { directionGlyph, formatPrice, formatSignedPercent } from "@/lib/format";
import { dailyChangePercent, seriesFromOpen, sessionChangePercent } from "@/lib/series";
import { polarityColor } from "@/lib/viz";
import type { Point } from "@/lib/series";

interface RowProps {
  ticker: string;
  price: number | null;
  changePercent: number | null;
  points: readonly Point[];
  selected: boolean;
  onSelect: (ticker: string) => void;
  onRemove: (ticker: string) => void;
}

function WatchlistRow({
  ticker,
  price,
  changePercent,
  points,
  selected,
  onSelect,
  onRemove,
}: RowProps) {
  const flash = usePriceFlash(price);
  const change = changePercent ?? 0;
  const color = polarityColor(change);

  return (
    <tr
      data-testid={`watchlist-row-${ticker}`}
      data-selected={selected || undefined}
      onClick={() => onSelect(ticker)}
      className={`group cursor-pointer border-l-2 transition-colors ${
        selected
          ? "border-l-accent bg-hover"
          : "border-l-transparent hover:bg-raised/60"
      }`}
    >
      <td className="py-1.5 pl-2.5 pr-1">
        <span className="font-semibold tracking-wide text-ink">{ticker}</span>
      </td>

      {/* The flashing cell. The class lands instantly and fades over 500ms. */}
      <td
        data-testid={`price-${ticker}`}
        className={`tnum flash-cell px-1 py-1.5 text-right font-medium ${flashClass(flash)}`}
      >
        {price === null ? <span className="text-ink-muted">—</span> : formatPrice(price)}
      </td>

      <td className="tnum px-1 py-1.5 text-right">
        {changePercent === null ? (
          <span className="text-ink-muted">—</span>
        ) : (
          // Secondary encoding: the glyph and the sign carry direction even
          // where the green/red hue cannot (CVD, print, forced-colors).
          <span style={{ color }} className="inline-flex items-center gap-1">
            <span aria-hidden className="text-[9px]">
              {directionGlyph(change)}
            </span>
            {formatSignedPercent(change)}
          </span>
        )}
      </td>

      <td className="py-1.5 pl-2 pr-1">
        <Sparkline points={points} />
      </td>

      <td className="py-1.5 pr-2 text-right">
        <button
          type="button"
          aria-label={`Remove ${ticker}`}
          onClick={(e) => {
            e.stopPropagation();
            onRemove(ticker);
          }}
          className="rounded px-1 text-ink-muted opacity-0 transition-opacity hover:text-loss focus-visible:opacity-100 group-hover:opacity-100"
        >
          ×
        </button>
      </td>
    </tr>
  );
}

export function WatchlistPanel() {
  const { watchlist, selectedTicker, selectTicker, addTicker, removeTicker, loading } =
    useTradingData();
  const { prices, history } = useMarketData();
  const [input, setInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleAdd(e: FormEvent) {
    e.preventDefault();
    const ticker = input.trim().toUpperCase();
    if (!ticker) return;

    setBusy(true);
    setError(null);
    try {
      await addTicker(ticker);
      setInput("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : `Could not add ${ticker}.`);
    } finally {
      setBusy(false);
    }
  }

  async function handleRemove(ticker: string) {
    setError(null);
    try {
      await removeTicker(ticker);
    } catch (err) {
      // e.g. 400 "cannot remove a ticker with an open position"
      setError(err instanceof ApiError ? err.message : `Could not remove ${ticker}.`);
    }
  }

  return (
    <section className="panel" aria-label="Watchlist">
      <header className="flex items-center justify-between border-b border-edge px-2.5 py-2">
        <h2 className="panel-title">Watchlist</h2>
        <span className="tnum text-[10px] text-ink-muted">{watchlist.length}</span>
      </header>

      <div className="scroll-thin min-h-0 flex-1 overflow-y-auto">
        <table className="w-full border-collapse text-[12px]">
          <caption className="sr-only">
            Watched tickers with live price, daily change and price trend
          </caption>
          <thead className="sticky top-0 z-10 bg-panel">
            <tr className="text-[9px] uppercase tracking-wider text-ink-muted">
              <th scope="col" className="py-1 pl-2.5 pr-1 text-left font-semibold">
                Symbol
              </th>
              <th scope="col" className="px-1 py-1 text-right font-semibold">
                Last
              </th>
              <th
                scope="col"
                title="Change since the session open — the same window the sparkline shows"
                className="px-1 py-1 text-right font-semibold"
              >
                Chg %
              </th>
              <th scope="col" className="py-1 pl-2 pr-1 text-left font-semibold">
                Trend
              </th>
              <th scope="col" className="w-6 py-1 pr-2">
                <span className="sr-only">Remove</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {watchlist.map((item) => {
              const tick = prices[item.ticker];
              const buffer = history[item.ticker] ?? [];
              const price = tick?.price ?? item.price;
              return (
                <WatchlistRow
                  key={item.ticker}
                  ticker={item.ticker}
                  price={price}
                  // Daily change: live price against the session open (PLAN §10).
                  // Degrades to the since-load buffer, then to the server's
                  // tick-over-tick value, so the column is never blank.
                  changePercent={
                    dailyChangePercent(item.open_price, price) ??
                    sessionChangePercent(buffer) ??
                    item.change_percent
                  }
                  // Anchored to the same open, so the sparkline and the number
                  // above cannot disagree in sign or hue.
                  points={seriesFromOpen(item.open_price, buffer)}
                  selected={selectedTicker === item.ticker}
                  onSelect={selectTicker}
                  onRemove={handleRemove}
                />
              );
            })}
          </tbody>
        </table>

        {watchlist.length === 0 ? (
          <p className="px-2.5 py-6 text-center text-[11px] text-ink-muted">
            {loading ? "Loading watchlist…" : "No tickers watched. Add one below."}
          </p>
        ) : null}
      </div>

      <form onSubmit={handleAdd} className="border-t border-edge p-2">
        <div className="flex gap-1.5">
          <label htmlFor="add-ticker" className="sr-only">
            Add ticker
          </label>
          <input
            id="add-ticker"
            value={input}
            onChange={(e) => setInput(e.target.value.toUpperCase())}
            placeholder="ADD TICKER"
            maxLength={8}
            autoComplete="off"
            className="field w-full text-[11px] uppercase"
          />
          <button
            type="submit"
            disabled={busy || !input.trim()}
            className="shrink-0 rounded border border-edge-strong bg-raised px-2.5 text-[11px] font-semibold text-ink transition-colors hover:border-series hover:text-series disabled:opacity-40"
          >
            Add
          </button>
        </div>
        {error ? (
          <p role="alert" className="mt-1.5 text-[10px] leading-tight text-loss">
            {error}
          </p>
        ) : null}
      </form>
    </section>
  );
}

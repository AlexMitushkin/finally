"use client";

/**
 * Trade bar: ticker + quantity, Buy and Sell. Market orders, instant fill,
 * no confirmation dialog (PLAN §2).
 *
 * Backend validation errors (insufficient cash / shares / unknown ticker) come
 * back as 400 {"detail": "..."} and are surfaced verbatim — the backend writes
 * them to be user-safe, so we do not rewrite them.
 */

import { useEffect, useState, type FormEvent } from "react";
import { useMarketData } from "@/hooks/useMarketData";
import { useTradingData } from "@/hooks/useTradingData";
import { ApiError } from "@/lib/api";
import { formatCurrency } from "@/lib/format";
import type { TradeSide } from "@/lib/types";

export function TradeBar() {
  const { selectedTicker, trade } = useTradingData();
  const { prices } = useMarketData();

  const [ticker, setTicker] = useState("");
  const [quantity, setQuantity] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Follow the watchlist selection, so clicking a ticker arms the trade bar.
  useEffect(() => {
    if (selectedTicker) setTicker(selectedTicker);
  }, [selectedTicker]);

  const qty = parseFloat(quantity);
  const validQty = Number.isFinite(qty) && qty > 0;
  const price = ticker ? prices[ticker.toUpperCase()]?.price : undefined;
  const estimate = validQty && price !== undefined ? price * qty : null;

  async function submit(side: TradeSide, e: FormEvent) {
    e.preventDefault();
    setError(null);
    setConfirmation(null);

    const symbol = ticker.trim().toUpperCase();
    if (!symbol) {
      setError("Enter a ticker.");
      return;
    }
    if (!validQty) {
      setError("Quantity must be greater than zero.");
      return;
    }

    setBusy(true);
    try {
      await trade(symbol, side, qty);
      setConfirmation(`${side === "buy" ? "Bought" : "Sold"} ${qty} ${symbol}`);
      setQuantity("");
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Trade failed. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel" aria-label="Trade">
      <form className="flex flex-wrap items-end gap-2 p-2.5">
        <div className="flex flex-col gap-1">
          <label htmlFor="trade-ticker" className="panel-title">
            Ticker
          </label>
          <input
            id="trade-ticker"
            value={ticker}
            onChange={(e) => setTicker(e.target.value.toUpperCase())}
            placeholder="AAPL"
            maxLength={8}
            autoComplete="off"
            className="field w-24 uppercase"
          />
        </div>

        <div className="flex flex-col gap-1">
          <label htmlFor="trade-qty" className="panel-title">
            Quantity
          </label>
          <input
            id="trade-qty"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            placeholder="0"
            inputMode="decimal"
            type="number"
            min="0"
            step="any"
            className="field w-24"
          />
        </div>

        <div className="flex min-w-[8rem] flex-col gap-1">
          <span className="panel-title">Est. cost</span>
          <span className="tnum py-1.5 text-[13px] font-medium text-ink">
            {estimate === null ? (
              <span className="text-ink-muted">—</span>
            ) : (
              formatCurrency(estimate)
            )}
          </span>
        </div>

        <div className="flex gap-2">
          {/*
           * Purple is the submit color (PLAN §2). It carries WHITE ink at 7.63:1.
           * Buy/Sell do not wear the gain/loss hues: those encode P&L polarity,
           * and a red "Sell" button would read as "this trade is a loss".
           */}
          <button
            type="submit"
            onClick={(e) => submit("buy", e)}
            disabled={busy}
            className="rounded bg-purple px-5 py-2 text-[12px] font-semibold tracking-wide text-white transition-opacity hover:opacity-90 disabled:opacity-40"
          >
            Buy
          </button>
          <button
            type="submit"
            onClick={(e) => submit("sell", e)}
            disabled={busy}
            className="rounded border border-purple bg-transparent px-5 py-2 text-[12px] font-semibold tracking-wide text-ink transition-colors hover:bg-purple/20 disabled:opacity-40"
          >
            Sell
          </button>
        </div>

        <div className="min-w-0 flex-1 pl-1">
          {error ? (
            <p role="alert" className="text-[11px] leading-tight text-loss">
              {error}
            </p>
          ) : confirmation ? (
            <p role="status" className="text-[11px] leading-tight text-gain">
              {confirmation}
            </p>
          ) : (
            <p className="text-[10px] leading-tight text-ink-muted">
              Market order · instant fill · no fees
            </p>
          )}
        </div>
      </form>
    </section>
  );
}

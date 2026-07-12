"use client";

import { Workstation } from "@/components/Workstation";
import { MarketDataProvider } from "@/hooks/useMarketData";
import { TradingDataProvider } from "@/hooks/useTradingData";

/**
 * The single page. One MarketDataProvider (one EventSource) wraps everything,
 * with TradingDataProvider owning all backend-derived state.
 */
export default function Page() {
  return (
    <MarketDataProvider>
      <TradingDataProvider>
        <Workstation />
      </TradingDataProvider>
    </MarketDataProvider>
  );
}

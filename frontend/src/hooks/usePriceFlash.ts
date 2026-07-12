"use client";

/**
 * The price flash.
 *
 * On every price CHANGE (not every render, and not every SSE frame — the value
 * must actually move), returns "up" or "down" for FLASH_MS, then null. The
 * consumer maps that to a CSS class whose background fades out via a transition.
 *
 * We derive the direction from the value we last rendered rather than from the
 * server's `previous_price`, so the flash tracks what the user actually saw.
 */

import { useEffect, useRef, useState } from "react";

/** Matches the CSS transition duration in globals.css. */
export const FLASH_MS = 500;

export type Flash = "up" | "down" | null;

export function usePriceFlash(price: number | null | undefined): Flash {
  const [flash, setFlash] = useState<Flash>(null);
  const previous = useRef<number | null | undefined>(undefined);

  useEffect(() => {
    const prev = previous.current;
    previous.current = price;

    // First observed value is a baseline, not a move.
    if (prev === undefined || prev === null || price === null || price === undefined) {
      return;
    }
    if (price === prev) return;

    setFlash(price > prev ? "up" : "down");
    const timer = setTimeout(() => setFlash(null), FLASH_MS);
    return () => clearTimeout(timer);
  }, [price]);

  return flash;
}

/** The CSS class for a flash state. Empty string when not flashing. */
export function flashClass(flash: Flash): string {
  if (flash === "up") return "flash-up";
  if (flash === "down") return "flash-down";
  return "";
}

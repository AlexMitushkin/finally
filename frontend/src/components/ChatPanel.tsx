"use client";

/**
 * The AI copilot panel.
 *
 * The chat endpoints (/api/chat, /api/chat/history) are built by the LLM
 * Engineer. This panel codes against the contract and MUST degrade gracefully
 * until they exist:
 *   - history 404/offline on mount  -> render empty, no error shouting
 *   - POST 404                      -> "assistant is not available" notice
 *   - POST 503                      -> "assistant is temporarily unavailable"
 *   - anything else                 -> the backend's `detail`, verbatim
 * A missing chat endpoint must never take down the trading terminal.
 *
 * Executed trades and watchlist changes from the response's `actions` object are
 * rendered inline as confirmation chips.
 */

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, api } from "@/lib/api";
import { useTradingData } from "@/hooks/useTradingData";
import { formatPrice } from "@/lib/format";
import type { ChatActions, ChatMessage } from "@/lib/types";

function ActionChips({ actions }: { actions: ChatActions }) {
  const trades = actions.trades ?? [];
  const changes = actions.watchlist_changes ?? [];
  if (trades.length === 0 && changes.length === 0) return null;

  return (
    <div className="mt-1.5 flex flex-wrap gap-1">
      {trades.map((t, i) => {
        const ok = t.status === "executed";
        return (
          <span
            key={`t-${t.ticker}-${i}`}
            data-testid="action-chip"
            title={t.error ?? undefined}
            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${
              ok
                ? "border-gain/40 bg-gain/10 text-gain"
                : "border-loss/40 bg-loss/10 text-loss"
            }`}
          >
            <span aria-hidden>{ok ? "✓" : "✕"}</span>
            <span className="uppercase">{t.side}</span>
            <span className="tnum">{t.quantity}</span>
            <span className="font-semibold">{t.ticker}</span>
            {ok && t.price !== null ? (
              <span className="tnum text-ink-secondary">@ ${formatPrice(t.price)}</span>
            ) : null}
            {!ok && t.error ? <span className="text-ink-secondary">— failed</span> : null}
          </span>
        );
      })}

      {changes.map((c, i) => {
        const ok = c.status === "executed";
        return (
          <span
            key={`w-${c.ticker}-${i}`}
            data-testid="action-chip"
            title={c.error ?? undefined}
            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${
              ok
                ? "border-series/40 bg-series/10 text-series"
                : "border-loss/40 bg-loss/10 text-loss"
            }`}
          >
            <span aria-hidden>{ok ? "✓" : "✕"}</span>
            <span>{c.action === "add" ? "Watch" : "Unwatch"}</span>
            <span className="font-semibold">{c.ticker}</span>
          </span>
        );
      })}
    </div>
  );
}

function Bubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === "user";
  return (
    <div
      data-testid={`chat-${message.role}`}
      className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
    >
      <div
        className={`max-w-[92%] whitespace-pre-wrap rounded-lg px-2.5 py-1.5 text-[12px] leading-relaxed ${
          isUser
            ? "bg-series/15 text-ink"
            : "border border-edge bg-raised text-ink-secondary"
        }`}
      >
        {message.content}
      </div>
      {message.actions ? <ActionChips actions={message.actions} /> : null}
    </div>
  );
}

function TypingIndicator() {
  return (
    <div data-testid="chat-loading" className="flex items-center gap-1 px-2.5 py-2">
      {[0, 1, 2].map((i) => (
        <span
          key={i}
          className="typing-dot size-1.5 rounded-full bg-ink-muted"
          style={{ animationDelay: `${i * 0.16}s` }}
        />
      ))}
      <span className="sr-only" role="status">
        FinAlly is thinking
      </span>
    </div>
  );
}

const SUGGESTIONS = [
  "How is my portfolio doing?",
  "Buy 5 shares of NVDA",
  "Am I too concentrated in tech?",
];

export function ChatPanel({ onCollapse }: { onCollapse: () => void }) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { refresh } = useTradingData();
  const endRef = useRef<HTMLDivElement>(null);

  // Restore the conversation on mount. A missing endpoint is not an error here —
  // it just means the LLM service isn't up yet.
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const history = await api.getChatHistory();
        if (!cancelled) setMessages(history);
      } catch {
        // Chat history unavailable: start empty, stay silent, keep the app alive.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, pending]);

  const send = useCallback(
    async (text: string) => {
      const content = text.trim();
      if (!content || pending) return;

      setError(null);
      setInput("");
      setPending(true);

      const optimistic: ChatMessage = {
        id: `local-${Date.now()}`,
        role: "user",
        content,
        actions: null,
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, optimistic]);

      try {
        const res = await api.sendChat(content);
        setMessages((prev) => [
          ...prev,
          {
            id: `assistant-${Date.now()}`,
            role: "assistant",
            content: res.message,
            actions: res.actions,
            created_at: res.created_at,
          },
        ]);

        // The assistant can execute trades and watchlist changes, so pull the
        // authoritative state back down whenever it acted.
        const acted =
          (res.actions?.trades?.length ?? 0) > 0 ||
          (res.actions?.watchlist_changes?.length ?? 0) > 0;
        if (acted) await refresh();
      } catch (err) {
        if (err instanceof ApiError) {
          if (err.isNotFound) {
            setError("The AI assistant is not available in this build yet.");
          } else if (err.isUnavailable || err.isOffline) {
            setError(err.message || "The AI assistant is temporarily unavailable.");
          } else {
            setError(err.message);
          }
        } else {
          setError("Something went wrong talking to the assistant.");
        }
      } finally {
        setPending(false);
      }
    },
    [pending, refresh],
  );

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void send(input);
  }

  return (
    <aside className="panel w-[340px] shrink-0" aria-label="AI assistant">
      <header className="flex items-center justify-between border-b border-edge px-3 py-2">
        <div className="flex items-center gap-2">
          <span
            aria-hidden
            className="size-1.5 rounded-full"
            style={{ backgroundColor: "#753991" }}
          />
          <h2 className="panel-title">FinAlly copilot</h2>
        </div>
        <button
          type="button"
          onClick={onCollapse}
          aria-label="Collapse assistant"
          className="rounded px-1.5 text-ink-muted transition-colors hover:text-ink"
        >
          ›
        </button>
      </header>

      <div className="scroll-thin min-h-0 flex-1 space-y-2.5 overflow-y-auto p-2.5">
        {messages.length === 0 && !pending ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 px-3 text-center">
            <p className="text-[11px] leading-relaxed text-ink-muted">
              Ask FinAlly to analyze your portfolio, suggest trades, or execute them
              for you.
            </p>
            <div className="flex flex-col gap-1.5">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => void send(s)}
                  className="rounded-full border border-edge-strong px-2.5 py-1 text-[10px] text-ink-secondary transition-colors hover:border-series hover:text-series"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m) => <Bubble key={m.id} message={m} />)
        )}

        {pending ? <TypingIndicator /> : null}
        {error ? (
          <p
            role="alert"
            className="rounded border border-loss/40 bg-loss/10 px-2.5 py-1.5 text-[11px] leading-relaxed text-loss"
          >
            {error}
          </p>
        ) : null}
        <div ref={endRef} />
      </div>

      <form onSubmit={handleSubmit} className="border-t border-edge p-2">
        <div className="flex gap-1.5">
          <label htmlFor="chat-input" className="sr-only">
            Message FinAlly
          </label>
          <input
            id="chat-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask FinAlly…"
            autoComplete="off"
            disabled={pending}
            className="field w-full text-[12px] normal-case disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={pending || !input.trim()}
            className="shrink-0 rounded bg-purple px-3 text-[12px] font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-40"
          >
            Send
          </button>
        </div>
      </form>
    </aside>
  );
}

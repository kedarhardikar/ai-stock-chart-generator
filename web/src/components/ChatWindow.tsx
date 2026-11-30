// Right side: header (Summarize now), the conversation, and the question box.

import { useEffect, useRef, useState } from "react";

import type { ChatState } from "../chatState";
import MessageView from "./MessageView";

export const EXAMPLES = [
  "Compare HDFC Bank and ICICI Bank over the last 2 years with a chart",
  "How did TCS do against NIFTY 50 since 2020?",
  "What is Reliance's RSI and 200-day average today?",
  "Which NIFTY 50 stock had the biggest drawdown in 2025?",
];

type Props = {
  state: ChatState;
  notice: string;
  llm: string;
  onSend: (text: string) => void;
  onSummarize: () => void;
  onNew: () => void;
};

export default function ChatWindow({ state, notice, llm, onSend, onSummarize, onNew }: Props) {
  const [draft, setDraft] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const finishedTurns = state.messages.filter((m) => m.role === "assistant" && m.status !== "streaming").length;

  // keep the newest text in view while an answer streams in
  const last = state.messages.at(-1);
  useEffect(() => {
    bottom.current?.scrollIntoView?.({ block: "end" });
  }, [state.messages.length, last?.text, last?.steps.length, last?.charts.length]);

  const submit = (text: string) => {
    if (!text.trim() || state.busy) return;
    onSend(text);
    setDraft("");
  };

  return (
    <main className="flex min-w-0 flex-1 flex-col">
      <header className="flex items-center gap-2 border-b border-slate-200 px-4 py-2.5 dark:border-slate-800">
        <h1 className="min-w-0 flex-1 truncate text-sm font-medium">
          {state.messages[0]?.text ?? "New chat"}
        </h1>
        {llm && (
          <span className="hidden rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600 sm:inline dark:bg-slate-800 dark:text-slate-400">
            {llm}
          </span>
        )}
        <button
          onClick={onSummarize}
          disabled={state.busy || finishedTurns === 0}
          title="Fold the conversation so far into a short summary the agents read instead"
          className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          Summarize now
        </button>
        <button
          onClick={onNew}
          className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium hover:bg-slate-100 md:hidden dark:border-slate-700 dark:hover:bg-slate-800"
        >
          New chat
        </button>
      </header>

      {notice && (
        <p role="status" className="bg-amber-50 px-4 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-200">
          {notice}
        </p>
      )}

      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl space-y-6 px-4 py-6">
          {state.summary && (
            <details className="rounded-lg bg-emerald-50 px-3 py-2 text-sm dark:bg-emerald-950/50">
              <summary className="cursor-pointer font-medium text-emerald-800 dark:text-emerald-300">
                Earlier turns are summarised (this is what the agents remember)
              </summary>
              <p className="mt-2 text-slate-700 dark:text-slate-300">{state.summary}</p>
            </details>
          )}

          {state.messages.length === 0 && (
            <section className="pt-10 text-center">
              <h2 className="text-2xl font-semibold">Ask about Indian stocks</h2>
              <p className="mt-2 text-sm text-slate-500">
                NSE end-of-day prices: returns, risk, indicators and charts. Analysis, not investment advice.
              </p>
              <div className="mt-6 grid gap-2 sm:grid-cols-2">
                {EXAMPLES.map((q) => (
                  <button
                    key={q}
                    onClick={() => submit(q)}
                    className="rounded-xl border border-slate-200 px-3 py-2.5 text-left text-sm hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-900"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </section>
          )}

          {state.messages.map((m) => (
            <MessageView key={m.id} message={m} />
          ))}
          <div ref={bottom} />
        </div>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit(draft);
        }}
        className="border-t border-slate-200 px-4 py-3 dark:border-slate-800"
      >
        <div className="mx-auto flex max-w-3xl items-end gap-2">
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault(); // Enter sends, Shift+Enter makes a new line
                submit(draft);
              }
            }}
            rows={1}
            placeholder={state.busy ? "dalalbot is answering…" : "Ask a question (Enter to send)"}
            aria-label="Your question"
            className="max-h-40 min-h-10 flex-1 resize-y rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-emerald-600 dark:border-slate-700 dark:bg-slate-900"
          />
          <button
            type="submit"
            disabled={state.busy || !draft.trim()}
            className="h-10 rounded-xl bg-emerald-600 px-4 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-40"
          >
            Send
          </button>
        </div>
      </form>
    </main>
  );
}

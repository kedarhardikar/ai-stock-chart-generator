// The one React hook that connects the screen to the backend: it holds the chat state
// (chatState.ts) and offers the actions the buttons call.

import { useCallback, useEffect, useReducer, useRef, useState } from "react";

import { ApiError, api } from "./api";
import { chatReducer, emptyState } from "./chatState";
import type { ThreadInfo } from "./types";

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function useChat() {
  const [state, dispatch] = useReducer(chatReducer, emptyState);
  const [threads, setThreads] = useState<ThreadInfo[]>([]);
  const [notice, setNotice] = useState(""); // a problem outside the chat (e.g. thread list failed)
  const [llm, setLlm] = useState(""); // which model answers, shown in the header
  const abort = useRef<AbortController | null>(null);

  const refreshThreads = useCallback(async () => {
    try {
      setThreads(await api.listThreads());
    } catch (e) {
      setNotice(message(e));
    }
  }, []);

  const newChat = useCallback(async () => {
    abort.current?.abort();
    let threadId: string;
    try {
      threadId = await api.newThread();
    } catch (e) {
      setNotice(message(e));
      // same format as the backend's ids, so the chat still works once the API is up
      threadId = `chat-${new Date().toISOString().replace(/\D/g, "").slice(0, 14)}-${Math.random().toString(16).slice(2, 6)}`;
    }
    dispatch({ type: "open", threadId });
    window.location.hash = threadId; // so a page reload comes back to this chat
  }, []);

  const openThread = useCallback(async (threadId: string) => {
    abort.current?.abort();
    try {
      dispatch({ type: "open", threadId, history: await api.history(threadId) });
    } catch (e) {
      // 404 = a chat with no question yet (only saved once something is asked): open it empty
      if (e instanceof ApiError && e.status === 404) dispatch({ type: "open", threadId });
      else setNotice(message(e));
    }
    window.location.hash = threadId;
  }, []);

  const send = useCallback(
    async (text: string) => {
      const question = text.trim();
      if (!question || !state.threadId || state.busy) return;
      dispatch({ type: "ask", text: question });
      abort.current = new AbortController();
      try {
        for await (const event of api.chat(state.threadId, question, abort.current.signal)) {
          dispatch({ type: "event", event });
        }
        setNotice(""); // the backend answered, so any earlier "isn't answering" notice is out of date
      } catch (e) {
        if ((e as Error).name !== "AbortError") dispatch({ type: "failed", error: message(e) });
      }
      dispatch({ type: "event", event: { event: "done", data: {} } }); // always end "busy"
      refreshThreads(); // a new chat now has a title in the sidebar
    },
    [state.threadId, state.busy, refreshThreads],
  );

  const summarizeNow = useCallback(async () => {
    if (!state.threadId) return;
    try {
      const result = await api.summarize(state.threadId);
      dispatch({ type: "summarized", summary: result.summary });
      setNotice(result.folded_turns ? "" : "Nothing new to summarise yet.");
    } catch (e) {
      setNotice(message(e));
    }
  }, [state.threadId]);

  // On first load: the sidebar list, and the chat in the address (#chat-...) or a new one.
  useEffect(() => {
    api.health().then((h) => setLlm(h.llm), (e) => setNotice(message(e)));
    refreshThreads();
    const fromUrl = decodeURIComponent(window.location.hash.slice(1));
    if (fromUrl) openThread(fromUrl);
    else newChat();
  }, [refreshThreads, openThread, newChat]);

  return { state, threads, notice, llm, send, newChat, openThread, summarizeNow };
}

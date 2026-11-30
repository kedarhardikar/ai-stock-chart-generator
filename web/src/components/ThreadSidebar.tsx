// Left column: "New chat" and the saved conversations, newest first.

import type { ThreadInfo } from "../types";

type Props = {
  threads: ThreadInfo[];
  activeId: string | null;
  onNew: () => void;
  onSelect: (threadId: string) => void;
};

/** "14:05" for today, "27 Nov" for older chats (in your own time zone). */
export function shortTime(iso: string, now = new Date()): string {
  const d = new Date(iso);
  return d.toDateString() === now.toDateString()
    ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString([], { day: "numeric", month: "short" });
}

export default function ThreadSidebar({ threads, activeId, onNew, onSelect }: Props) {
  return (
    <aside className="hidden w-64 shrink-0 flex-col border-r border-slate-200 bg-slate-50 md:flex dark:border-slate-800 dark:bg-slate-900">
      <div className="flex items-center gap-2 px-4 pt-4 pb-3">
        <span className="grid size-7 place-items-center rounded-md bg-emerald-600 text-sm font-bold text-white">d</span>
        <span className="font-semibold">dalalbot</span>
      </div>
      <div className="px-3 pb-3">
        <button
          onClick={onNew}
          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700"
        >
          + New chat
        </button>
      </div>
      <nav aria-label="Saved chats" className="flex-1 overflow-y-auto px-2 pb-4">
        {threads.length === 0 && <p className="px-2 text-sm text-slate-500">No saved chats yet.</p>}
        <ul className="space-y-0.5">
          {threads.map((t) => (
            <li key={t.thread_id}>
              <button
                onClick={() => onSelect(t.thread_id)}
                aria-current={t.thread_id === activeId ? "page" : undefined}
                className={`w-full rounded-md px-2 py-2 text-left text-sm hover:bg-slate-200/70 dark:hover:bg-slate-800 ${
                  t.thread_id === activeId ? "bg-slate-200 dark:bg-slate-800" : ""
                }`}
              >
                <span className="line-clamp-2">{t.title}</span>
                <span className="text-xs text-slate-500">{shortTime(t.last_activity)}</span>
              </button>
            </li>
          ))}
        </ul>
      </nav>
    </aside>
  );
}

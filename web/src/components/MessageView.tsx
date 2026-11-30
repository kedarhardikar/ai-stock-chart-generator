// One message: the user's question (right) or dalalbot's answer (left) with its steps and charts.

import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { ChatMessage } from "../types";
import ChartCard from "./ChartCard";
import StepList from "./StepList";

export default function MessageView({ message }: { message: ChatMessage }) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <p className="max-w-[80%] rounded-2xl rounded-br-sm bg-emerald-600 px-4 py-2 whitespace-pre-wrap text-white">
          {message.text}
        </p>
      </div>
    );
  }

  const streaming = message.status === "streaming";
  return (
    <article aria-label="dalalbot's answer" aria-busy={streaming} className="max-w-full">
      <StepList steps={message.steps} live={streaming} />
      {message.text ? (
        <div className="markdown">
          <Markdown remarkPlugins={[remarkGfm]}>{message.text}</Markdown>
        </div>
      ) : (
        streaming && <p className="animate-pulse text-sm text-slate-500">Working on it…</p>
      )}
      {message.charts.map((c) => (
        <ChartCard key={c.json_url ?? c.title} chart={c} />
      ))}
      {message.status === "error" && (
        <p role="alert" className="mt-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          Something went wrong: {message.error}
        </p>
      )}
    </article>
  );
}

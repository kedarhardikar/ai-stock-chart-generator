// What the team did for one answer: supervisor decisions, tool calls, worker reports.
// While answering, the latest step is shown live; afterwards they fold into "N steps".

import type { Step } from "../types";

const WORKER_COLOURS: Record<string, string> = {
  supervisor: "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200",
  data: "bg-sky-100 text-sky-800 dark:bg-sky-900/60 dark:text-sky-200",
  analyst: "bg-violet-100 text-violet-800 dark:bg-violet-900/60 dark:text-violet-200",
  viz: "bg-amber-100 text-amber-800 dark:bg-amber-900/60 dark:text-amber-200",
  memory: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-200",
};

function Badge({ who }: { who: string }) {
  return (
    <span className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${WORKER_COLOURS[who] ?? WORKER_COLOURS.supervisor}`}>
      {who}
    </span>
  );
}

function shortArgs(args: Record<string, unknown>): string {
  const text = Object.entries(args)
    .map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(",") : String(v)}`)
    .join(", ");
  return text.length > 80 ? text.slice(0, 77) + "..." : text;
}

/** One step as a line of text, e.g. "analyst → analyze_stocks(symbols=TCS,INFY)". */
export function describe(step: Step): { who: string; text: string } {
  switch (step.kind) {
    case "route":
      return { who: "supervisor", text: step.next === "finish" ? "→ writing the answer" : `→ ${step.next}: ${step.task}` };
    case "tool_call":
      return { who: step.worker, text: `${step.tool}(${shortArgs(step.args)})` };
    case "tool_result":
      return { who: step.worker, text: `↳ ${step.text}` };
    case "report":
      return { who: step.worker, text: `report: ${step.text}` };
    case "summary":
      return { who: "memory", text: "older turns summarised" };
  }
}

function StepLine({ step }: { step: Step }) {
  const { who, text } = describe(step);
  return (
    <li className="flex items-start gap-2">
      <Badge who={who} />
      <span className="line-clamp-2 min-w-0 flex-1 break-words text-slate-600 dark:text-slate-400">{text}</span>
    </li>
  );
}

export default function StepList({ steps, live }: { steps: Step[]; live: boolean }) {
  if (!steps.length) return null;
  return (
    <div className="mb-2 text-xs">
      {live && (
        <ul aria-live="polite" className="mb-1">
          <StepLine step={steps.at(-1)!} />
        </ul>
      )}
      <details>
        <summary className="cursor-pointer text-slate-500 select-none hover:text-slate-700 dark:hover:text-slate-300">
          {steps.length} step{steps.length === 1 ? "" : "s"}
        </summary>
        <ul className="mt-2 space-y-1.5 border-l-2 border-slate-200 pl-3 dark:border-slate-700">
          {steps.map((s, i) => (
            <StepLine key={i} step={s} />
          ))}
        </ul>
      </details>
    </div>
  );
}

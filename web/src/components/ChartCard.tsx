// A chart inside the chat. The backend saved it as Plotly JSON; we fetch it and let Plotly draw it.
// Plotly is big (~4 MB), so it is only downloaded the first time a chart appears.

import { useEffect, useRef, useState } from "react";

import type { Chart } from "../types";

type Figure = { data: unknown[]; layout?: Record<string, unknown> };

export default function ChartCard({ chart }: { chart: Chart }) {
  const box = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const element = box.current;
    if (!element || !chart.json_url) return;
    let cancelled = false;
    let plotly: typeof import("plotly.js-dist-min").default | null = null;
    (async () => {
      try {
        const [figure, module] = await Promise.all([
          fetch(chart.json_url!).then((r) => {
            if (!r.ok) throw new Error(`chart file not found (${r.status})`);
            return r.json() as Promise<Figure>;
          }),
          import("plotly.js-dist-min"),
        ]);
        if (cancelled) return;
        plotly = module.default;
        const text = getComputedStyle(element).color; // follow light / dark mode
        const grid = { gridcolor: "rgba(128,128,128,0.2)", zerolinecolor: "rgba(128,128,128,0.35)" }; // subtle in both modes
        const layout = figure.layout ?? {};
        await plotly.react(
          element,
          figure.data,
          {
            ...layout,
            xaxis: { ...(layout.xaxis as object), ...grid },
            yaxis: { ...(layout.yaxis as object), ...grid },
            title: undefined, // the card shows the title
            autosize: true,
            height: 340,
            margin: { l: 50, r: 20, t: 20, b: 40 },
            paper_bgcolor: "rgba(0,0,0,0)",
            plot_bgcolor: "rgba(0,0,0,0)",
            font: { color: text },
            legend: { orientation: "h", y: -0.15 },
          },
          { responsive: true, displaylogo: false },
        );
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      cancelled = true;
      if (plotly) plotly.purge(element);
    };
  }, [chart.json_url]);

  return (
    <figure className="mt-3 rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      <figcaption className="mb-1 flex items-center justify-between gap-2 text-sm">
        <span className="font-medium">{chart.title}</span>
        {chart.html_url && (
          <a href={chart.html_url} target="_blank" rel="noreferrer" className="text-xs text-emerald-700 hover:underline dark:text-emerald-400">
            Open full chart ↗
          </a>
        )}
      </figcaption>
      {error ? (
        <p role="alert" className="text-sm text-red-600">
          Couldn't draw the chart: {error}
        </p>
      ) : (
        <div ref={box} data-testid="plot" className="min-h-[340px] w-full text-slate-700 dark:text-slate-300" />
      )}
    </figure>
  );
}

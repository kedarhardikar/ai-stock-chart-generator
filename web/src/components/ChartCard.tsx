// A chart inside the chat. The backend saved it as Plotly JSON; we fetch it and let Plotly draw it.
// Plotly is big (~4 MB), so it is only downloaded the first time a chart appears.

import { useEffect, useRef, useState } from "react";

import { themeLayout } from "../chartLayout";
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
        await plotly.react(element, figure.data, themeLayout(figure.layout ?? {}, text), {
          responsive: true,
          displaylogo: false,
        });
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    })();
    // Switching light <-> dark while the chart is on screen: re-colour its text.
    const scheme = window.matchMedia?.("(prefers-color-scheme: dark)");
    const recolour = () => {
      if (plotly) void plotly.relayout(element, { font: { color: getComputedStyle(element).color } });
    };
    scheme?.addEventListener?.("change", recolour);
    return () => {
      cancelled = true;
      scheme?.removeEventListener?.("change", recolour);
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

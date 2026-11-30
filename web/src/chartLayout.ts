// Fit a saved Plotly layout into the chat: transparent background, text in the page's colour
// (so light and dark mode both work), subtle grid lines on EVERY axis (multi-panel charts have
// xaxis2, yaxis3, ...), and keep the chart's own height when it has several panels.

type Layout = Record<string, unknown>;

export const DEFAULT_HEIGHT = 340;
const GRID = { gridcolor: "rgba(128,128,128,0.2)", zerolinecolor: "rgba(128,128,128,0.35)", linecolor: "rgba(128,128,128,0.35)" };
const AXIS = /^[xy]axis\d*$/;

export function themeLayout(layout: Layout, textColor: string): Layout {
  const axes: Layout = {};
  for (const [key, value] of Object.entries(layout)) {
    if (AXIS.test(key)) axes[key] = { ...(value as object), ...GRID };
  }
  axes.xaxis ??= { ...GRID };
  axes.yaxis ??= { ...GRID };
  // make_subplots puts each panel's title in an annotation: leave room for the top one
  const panelTitles = Array.isArray(layout.annotations) && layout.annotations.length > 0;
  return {
    ...layout,
    ...axes,
    title: undefined, // the card shows the title
    autosize: true,
    height: typeof layout.height === "number" ? layout.height : DEFAULT_HEIGHT,
    margin: { l: 55, r: 20, t: panelTitles ? 40 : 20, b: 40 },
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: { color: textColor },
    legend: { orientation: "h", y: -0.15 },
  };
}

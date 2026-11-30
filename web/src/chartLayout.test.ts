import { describe, expect, it } from "vitest";

import { DEFAULT_HEIGHT, themeLayout } from "./chartLayout";

describe("themeLayout", () => {
  it("styles a simple chart for the chat", () => {
    const out = themeLayout({ title: { text: "TCS" }, xaxis: { title: { text: "Date" } } }, "rgb(1, 2, 3)");
    expect(out.title).toBeUndefined(); // the card shows it
    expect(out.height).toBe(DEFAULT_HEIGHT);
    expect(out.font).toEqual({ color: "rgb(1, 2, 3)" });
    expect(out.paper_bgcolor).toBe("rgba(0,0,0,0)");
    expect(out.xaxis).toMatchObject({ title: { text: "Date" }, gridcolor: "rgba(128,128,128,0.2)" });
    expect(out.yaxis).toMatchObject({ gridcolor: "rgba(128,128,128,0.2)" }); // added even if missing
    expect(out.margin).toMatchObject({ t: 20 });
  });

  it("styles every panel of a multi-panel chart and keeps its height", () => {
    const layout = {
      height: 560,
      xaxis: { rangeslider: { visible: false } },
      xaxis2: { matches: "x" },
      yaxis: {},
      yaxis2: { range: [0, 100] },
      annotations: [{ text: "Price" }, { text: "RSI 14" }], // subplot titles
    };
    const out = themeLayout(layout, "white");
    expect(out.height).toBe(560);
    expect(out.margin).toMatchObject({ t: 40 }); // room for the top panel's title
    expect(out.xaxis2).toMatchObject({ matches: "x", gridcolor: "rgba(128,128,128,0.2)" });
    expect(out.yaxis2).toMatchObject({ range: [0, 100], gridcolor: "rgba(128,128,128,0.2)" });
    expect(out.xaxis).toMatchObject({ rangeslider: { visible: false } }); // candlestick: no range slider
    expect(out.annotations).toEqual(layout.annotations);
  });
});

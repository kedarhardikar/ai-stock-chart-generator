// plotly.js-dist-min ships without TypeScript types; this is the small part of it we use.
declare module "plotly.js-dist-min" {
  const Plotly: {
    react(element: HTMLElement, data: unknown[], layout?: object, config?: object): Promise<unknown>;
    relayout(element: HTMLElement, update: object): Promise<unknown>;
    purge(element: HTMLElement): void;
  };
  export default Plotly;
}

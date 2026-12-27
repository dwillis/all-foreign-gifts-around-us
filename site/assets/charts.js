// Charts. Plot and d3 are loaded as globals from vendor/.
import { count, el, median, money, plural, shortMoney, sum } from "./app.js";

const { Plot, d3 } = window;

export const METRICS = {
  gifts: { label: "Number of gifts", of: (gifts) => gifts.length, format: count },
  total: { label: "Total value", of: sum, format: shortMoney },
  median: { label: "Typical (median) value", of: (gifts) => median(gifts.map((g) => g.value)), format: money },
};

const surname = (president) => president.replace(/ Jr\.$/, "").split(" ").at(-1);

/** Redraw when the container's width changes. */
export function responsive(container, draw) {
  let width = 0;
  container.observer?.disconnect();
  container.observer = new ResizeObserver(() => {
    const next = Math.floor(container.clientWidth);
    if (next && next !== width) container.replaceChildren(draw((width = next)));
  });
  container.observer.observe(container);
  width = Math.floor(container.clientWidth);
  if (width) container.replaceChildren(draw(width));
}

export function byYear(gifts, summary, metric) {
  const groups = d3.group(gifts, (g) => g.year);
  return d3.range(summary.firstYear, summary.lastYear + 1).map((year) => {
    const items = groups.get(year) ?? [];
    return { year, gifts: items.length, value: METRICS[metric].of(items) ?? 0, items };
  });
}

/** Columns per year, with administrations marked along the top. */
export function yearChart(container, gifts, summary, { metric = "gifts", height = 280 } = {}) {
  const { label, format } = METRICS[metric];
  const years = byYear(gifts, summary, metric);
  const max = d3.max(years, (d) => d.value) || 1;
  const terms = summary.presidents
    .map(([start, name], i, all) => ({
      name: surname(name),
      from: Math.max(+start.slice(0, 4), summary.firstYear),
      to: Math.min(all[i + 1] ? +all[i + 1][0].slice(0, 4) - 1 : summary.lastYear, summary.lastYear),
    }))
    .filter((term) => term.from <= term.to);
  const limits = years.map(({ year }) => ({
    year,
    limit: summary.thresholds.findLast(([start]) => start <= year)?.[1],
  }));

  responsive(container, (width) => {
    const narrow = width < 520;
    const top = max * 1.14;
    // Counts are whole numbers, so their ticks must be too.
    const ticks = d3.ticks(0, top, 4).filter((n) => metric !== "gifts" || Number.isInteger(n));
    return Plot.plot({
      width,
      height: narrow ? Math.min(height, 240) : height,
      marginLeft: 52,
      marginTop: 26,
      marginBottom: 28,
      ariaLabel: `${label} by year received`,
      style: { background: "none", fontSize: "12px", overflow: "visible" },
      x: { type: "band", domain: years.map((d) => d.year), paddingInner: narrow ? 0.25 : 0.5, paddingOuter: 0.1 },
      y: { domain: [0, top] },
      marks: [
        Plot.gridY({ ticks, stroke: "var(--line)", strokeOpacity: 1 }),
        Plot.axisY({ ticks, tickSize: 0, label: null, tickFormat: metric === "gifts" ? count : (n) => `$${d3.format("~s")(n)}`, fill: "var(--muted)" }),
        Plot.axisX({
          tickSize: 0,
          label: null,
          ticks: years.map((d) => d.year).filter((y) => !narrow || y % 5 === 0),
          tickFormat: (y) => (narrow || width < 760 ? `’${String(y).slice(2)}` : String(y)),
          fill: "var(--muted)",
        }),
        Plot.ruleX(terms.slice(1), { x: "from", y1: 0, y2: top, dx: -(width - 70) / years.length / 2, stroke: "var(--line-strong)" }),
        Plot.text(terms, {
          x: "from", y: top, text: "name", dy: -10, textAnchor: "start",
          dx: -(width - 70) / years.length / 2 + 5, fill: "var(--muted)",
        }),
        Plot.barY(years, { x: "year", y: "value", fill: "var(--series)", ry1: 3 }),
        metric === "median"
          ? Plot.line(limits, { x: "year", y: "limit", stroke: "var(--ink)", strokeWidth: 1.5, strokeDasharray: "6 4", curve: "step" })
          : null,
        Plot.ruleY([0], { stroke: "var(--line-strong)" }),
        Plot.tip(
          years,
          Plot.pointerX({
            x: "year", y: "value", fill: "var(--surface)", stroke: "var(--line-strong)", anchor: "bottom", lineHeight: 1.35,
            title: (d) =>
              [
                String(d.year),
                `${label}: ${d.gifts || metric === "gifts" ? format(d.value) : "none"}`,
                metric === "gifts" ? null : plural(d.gifts, "gift"),
                metric === "median" ? `Reporting threshold: ${money(limits.find((l) => l.year === d.year).limit)}` : null,
              ]
                .filter(Boolean)
                .join("\n"),
          }),
        ),
      ],
    });
  });
}

/** The same numbers as a table, for screen readers and copying. */
export function yearTable(gifts, summary) {
  const rows = byYear(gifts, summary, "gifts");
  return el(
    "details",
    { class: "as-table" },
    el("summary", {}, "Show as a table"),
    el(
      "table",
      {},
      el("thead", {}, el("tr", {}, ["Year", "Gifts", "Total value", "Median value"].map((h, i) => el("th", { class: i && "num" }, h)))),
      el(
        "tbody",
        {},
        rows.map((d) =>
          el(
            "tr",
            {},
            el("td", {}, String(d.year)),
            el("td", { class: "num" }, count(d.gifts)),
            el("td", { class: "num" }, d.gifts ? money(sum(d.items)) : "–"),
            el("td", { class: "num" }, d.gifts ? money(median(d.items.map((g) => g.value))) : "–"),
          ),
        ),
      ),
    ),
  );
}

/** A year chart with its metric switch and table. Returns an update(gifts) function. */
export function trend(container, gifts, summary, options = {}) {
  let metric = "gifts";
  let current = gifts;
  const plot = el("div", { class: "plot" });
  const table = el("div");
  const note = el("p", { class: "note" });
  const buttons = Object.entries(METRICS).map(([key, { label }]) =>
    el("button", { type: "button", "aria-pressed": String(key === metric), onclick: () => { metric = key; draw(); } }, label),
  );
  const draw = () => {
    buttons.forEach((button, i) => button.setAttribute("aria-pressed", String(Object.keys(METRICS)[i] === metric)));
    yearChart(plot, current, summary, { metric, ...options });
    table.replaceChildren(yearTable(current, summary));
    const undated = current.filter((g) => !g.year).length;
    note.textContent = [
      metric === "median" ? "The dashed line is the value above which a gift had to be reported." : "",
      "Few reports cover 2005–07, and later years can still grow as agencies file late.",
      metric === "gifts" ? "" : "Values are not adjusted for inflation.",
      undated ? `${plural(undated, "undated gift")} not shown.` : "",
    ].filter(Boolean).join(" ");
  };
  container.replaceChildren(el("div", { class: "switch", role: "group", "aria-label": "Measure" }, buttons), plot, note, table);
  draw();
  return (next) => { current = next; draw(); };
}

/** Tiny per-year columns, sharing no axis: shape only. */
export function sparkline(gifts, summary, { width = 120, height = 28, max } = {}) {
  const years = byYear(gifts, summary, "gifts");
  const y = d3.scaleLinear([0, max ?? (d3.max(years, (d) => d.gifts) || 1)], [0, height]);
  const step = width / years.length;
  const svg = d3.create("svg").attr("viewBox", `0 0 ${width} ${height}`).attr("class", "spark").attr("aria-hidden", "true");
  svg.selectAll("rect").data(years).join("rect")
    .attr("x", (_, i) => i * step + 0.75).attr("width", step - 1.5)
    .attr("y", (d) => height - y(d.gifts)).attr("height", (d) => y(d.gifts))
    .append("title").text((d) => `${d.year}: ${plural(d.gifts, "gift")}`);
  return svg.node();
}

/** Ranked horizontal bars built from HTML, so every row is a real link. */
export function barList(groups, { limit = 10, href, value = (g) => g.items.length, format = count } = {}) {
  const shown = groups.slice(0, limit);
  const max = Math.max(...shown.map(value), 1);
  return el(
    "ol",
    { class: "bars" },
    shown.map((group) =>
      el(
        "li",
        {},
        el(
          "a",
          { href: href(group.key), title: `${group.key}: ${plural(group.items.length, "gift")}, ${shortMoney(sum(group.items))}` },
          el("span", { class: "label" }, group.key),
          el("span", { class: "track" }, el("span", { class: "bar", style: `width:${(value(group) / max) * 100}%` })),
          el("span", { class: "num" }, format(value(group))),
        ),
      ),
    ),
  );
}

/** Middle 80% of values per type, with the median marked, on a log scale. */
export function valueRanges(container, groups) {
  const data = groups
    .map(({ key, items }) => {
      const values = items.map((g) => g.value).filter((v) => v > 0).sort(d3.ascending);
      return { type: key, n: values.length, low: d3.quantile(values, 0.1), mid: d3.median(values), high: d3.quantile(values, 0.9) };
    })
    .filter((d) => d.n >= 10)
    .sort((a, b) => b.mid - a.mid);
  const [low, high] = [d3.min(data, (d) => d.low) * 0.9, d3.max(data, (d) => d.high) * 1.1];
  responsive(container, (width) => {
    const ticks = (width < 520 ? [200, 1000, 5000] : [100, 200, 500, 1000, 2000, 5000, 10000]).filter((n) => n >= low && n <= high);
    return Plot.plot({
      width,
      height: data.length * 27 + 46,
      marginLeft: width < 520 ? 150 : 200,
      marginRight: 18,
      marginTop: 24,
      ariaLabel: "Range of values by gift type",
      style: { background: "none", fontSize: "12.5px", overflow: "visible" },
      x: { type: "log", domain: [low, high] },
      y: { domain: data.map((d) => d.type) },
      marks: [
        Plot.gridX({ ticks, stroke: "var(--line)", strokeOpacity: 1 }),
        Plot.axisX({ anchor: "top", ticks, tickFormat: money, tickSize: 0, label: null, fill: "var(--muted)" }),
        Plot.axisY({ tickSize: 0, label: null, lineWidth: 13, fill: "var(--ink)" }),
        Plot.link(data, { x1: "low", x2: "high", y1: "type", y2: "type", stroke: "var(--series-soft)", strokeWidth: 8, strokeLinecap: "round" }),
        Plot.dot(data, { x: "mid", y: "type", r: 5, fill: "var(--series)", stroke: "var(--surface)", strokeWidth: 2 }),
        Plot.tip(data, Plot.pointerY({
          x: "mid", y: "type", fill: "var(--surface)", stroke: "var(--line-strong)", lineHeight: 1.35,
          title: (d) => `${d.type}\nMedian ${money(d.mid)}\nMost fall between ${money(d.low)} and ${money(d.high)}\n${plural(d.n, "valued gift")}`,
        })),
      ],
    });
  });
}

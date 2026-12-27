// Compares first families by year in office. See "How this works" on the page.
import { $, count, el, getJSON, giftList, giverUrl, groupBy, isCountry, median, money, plural, shortMoney, start, sum } from "./app.js";
import { barList, responsive } from "./charts.js";

const { Plot, d3 } = window;

const dollars = (gifts) => gifts.reduce((total, gift) => total + gift.value2024, 0);
const topShare = (gifts, n = 5) =>
  gifts.length ? d3.sum(gifts.map((g) => g.value2024).sort(d3.descending).slice(0, n)) / dollars(gifts) : null;

const MEASURES = {
  gifts: { label: "Gifts per year", of: (gifts) => gifts.length, format: count, noun: "gifts" },
  typical: { label: "Typical gift", of: (gifts) => median(gifts.map((g) => g.value2024)), format: money, noun: "median gift value" },
  value: { label: "Value per year", of: dollars, format: shortMoney, noun: "total value" },
  countries: {
    label: "Giving countries",
    of: (gifts) => new Set(gifts.map((g) => g.country).filter(Boolean)).size,
    format: count,
    noun: "giving countries",
  },
};
const whole = (measure) => measure === "gifts" || measure === "countries";
const axisFormat = (measure) => (whole(measure) ? count : (n) => `$${d3.format("~s")(n)}`);

const surname = (name) => name.replace(/ Jr\.$/, "").split(" ").at(-1);

function describe(presidents) {
  const terms = d3.rollup(presidents, (p) => p.length, (p) => p.name);
  return presidents.map((p) => {
    const from = +p.start.slice(0, 4);
    const to = p.end ? +p.end.slice(0, 4) : null;
    return {
      ...p,
      id: p.start,
      label: terms.get(p.name) > 1 ? `${surname(p.name)}, ${from}` : surname(p.name),
      served: to ? to - from : 4,
      from,
      to,
    };
  });
}

const yearList = (years) =>
  !years.length ? "None" : years.length === 1 ? `Year ${years[0]}` : `Years ${years[0]}–${years.at(-1)}`;

/** Each president's fully reported years, with the measure worked out for each one. */
const measured = (president, measure) =>
  president.fullYears.map((year) => {
    const gifts = president.gifts.filter((g) => g.termYear === year);
    return { president: president.label, year, value: MEASURES[measure].of(gifts) ?? 0, only: president.fullYears.length === 1 };
  });

const middle = (president, measure) => median(measured(president, measure).map((d) => d.value));

function dotChart(container, presidents, measure) {
  const { label, format, noun } = MEASURES[measure];
  const dots = presidents.flatMap((p) => measured(p, measure));
  const mids = presidents
    .filter((p) => p.fullYears.length > 1)
    .map((p) => ({ president: p.label, value: middle(p, measure) }));
  responsive(container, (width) =>
    Plot.plot({
      width,
      height: presidents.length * 62 + 34,
      marginLeft: 74,
      marginRight: 26,
      marginTop: 28,
      marginBottom: 6,
      ariaLabel: `${label}, by president`,
      style: { background: "none", fontSize: "13px", overflow: "visible" },
      x: { domain: [0, d3.max(dots, (d) => d.value) * 1.04 || 1] },
      y: { type: "band", domain: presidents.map((p) => p.label), padding: 0.3 },
      marks: [
        Plot.gridX({ ticks: width < 520 ? 4 : 7, stroke: "var(--line)", strokeOpacity: 1 }),
        Plot.axisX({ anchor: "top", ticks: width < 520 ? 4 : 7, tickSize: 0, label: null, tickFormat: axisFormat(measure), fill: "var(--muted)" }),
        Plot.axisY({ tickSize: 0, label: null, fill: "var(--ink)" }),
        Plot.dot(dots, {
          x: "value", y: "president", r: 6,
          fill: (d) => (d.only ? "var(--surface)" : "var(--series)"), fillOpacity: (d) => (d.only ? 1 : 0.55),
          stroke: "var(--series)", strokeWidth: 1.5,
        }),
        Plot.tickX(mids, { x: "value", y: "president", stroke: "var(--ink)", strokeWidth: 2.5 }),
        Plot.text(mids, { x: "value", y: "president", dy: -27, text: (d) => format(d.value), fontWeight: 600, fill: "var(--ink)" }),
        Plot.text(dots.filter((d) => d.only), {
          x: "value", y: "president", dy: -18, text: (d) => `${format(d.value)}, one year only`, fill: "var(--muted)",
        }),
        Plot.tip(dots, Plot.pointer({
          x: "value", y: "president", fill: "var(--surface)", stroke: "var(--line-strong)", lineHeight: 1.35,
          title: (d) => `${d.president}, year ${d.year}\n${format(d.value)} ${whole(measure) ? noun : `(${noun})`}`,
        })),
      ],
    }),
  );
}

const hatch = () => {
  const defs = d3.create("svg:defs");
  const pattern = defs.append("pattern").attr("id", "hatch").attr("width", 6).attr("height", 6)
    .attr("patternUnits", "userSpaceOnUse").attr("patternTransform", "rotate(45)");
  pattern.append("line").attr("y2", 6).attr("stroke", "var(--line-strong)").attr("stroke-width", 1.5);
  return defs.node();
};

function yearsChart(container, president, measure, max) {
  const { label, format } = MEASURES[measure];
  const bars = measured(president, measure);
  const missing = d3.range(1, president.served + 1).filter((year) => !president.fullYears.includes(year));
  const ticks = d3.ticks(0, max, 3);
  responsive(container, (width) =>
    Plot.plot({
      width,
      height: 170,
      marginLeft: 42,
      marginRight: 0,
      marginTop: 10,
      marginBottom: 24,
      ariaLabel: `${label} for each of ${president.name}'s years in office`,
      style: { background: "none", fontSize: "12px", overflow: "visible" },
      x: { type: "band", domain: d3.range(1, 9), paddingInner: 0.3, paddingOuter: 0.1 },
      y: { domain: [0, max * 1.05] },
      marks: [
        hatch,
        Plot.gridY({ ticks, stroke: "var(--line)", strokeOpacity: 1 }),
        Plot.axisY({ ticks, tickSize: 0, label: null, tickFormat: axisFormat(measure), fill: "var(--muted)" }),
        Plot.axisX({ tickSize: 0, label: null, fill: "var(--muted)" }),
        Plot.barY(missing, { x: (y) => y, y1: 0, y2: max * 1.05, fill: "url(#hatch)" }),
        Plot.barY(bars, { x: "year", y: "value", fill: "var(--series)", ry1: 3 }),
        Plot.ruleY([0], { stroke: "var(--line-strong)" }),
        Plot.tip(
          [...bars, ...missing.map((year) => ({ year, value: max / 2, missing: true }))],
          Plot.pointerX({
            x: "year", y: "value", fill: "var(--surface)", stroke: "var(--line-strong)", lineHeight: 1.35, anchor: "bottom",
            title: (d) => `Year ${d.year}, from Jan. 20, ${president.from + d.year - 1}\n${d.missing ? "Not fully reported" : `${label.replace(" per year", "")}: ${format(d.value)}`}`,
          }),
        ),
      ],
    }),
  );
}

function table(presidents) {
  const cell = (value, format) => el("td", { class: "num" }, value == null ? "–" : format(value));
  return el(
    "table",
    {},
    el("thead", {}, el("tr", {},
      el("th", {}, "President"), el("th", {}, "Years used"),
      Object.values(MEASURES).map((m) => el("th", { class: "num" }, m.label)),
      el("th", { class: "num" }, "Value in five largest"))),
    el("tbody", {}, presidents.map((p) =>
      el("tr", {},
        el("td", {}, p.label),
        el("td", {}, `${yearList(p.fullYears)} of ${p.served}`),
        Object.entries(MEASURES).map(([key, m]) => cell(middle(p, key), m.format)),
        cell(topShare(p.counted), (share) => `${Math.round(share * 100)}%`)))),
  );
}

function relation(president, gift) {
  const relations = new Set(gift.recipients.map((name) => president.family[name]).filter(Boolean));
  return relations.size > 1 ? "Shared" : [...relations][0];
}

function profile(president) {
  const { counted } = president;
  const years = president.fullYears.length;
  const box = (title, ...content) => el("div", {}, el("h3", {}, title), ...content);
  const relations = groupBy(counted, (g) => relation(president, g));
  return el(
    "section",
    { class: "panel" },
    el("h2", {}, `${president.name}, ${president.from}–${president.to ?? "now"}`),
    el("p", { class: "note", style: "margin:-0.4rem 0 1rem" },
      `${plural(counted.length, "gift")} in ${years === 1 ? "one full year" : `${years} full years`}. `, president.note),
    el("div", { class: "columns" },
      box("Who received", el("ul", { class: "shares" }, relations.map((r) =>
        el("li", {}, el("span", {}, r.key), el("span", { class: "num" }, `${Math.round((r.items.length / counted.length) * 100)}%`))))),
      box("Top givers", barList(groupBy(counted, (g) => g.giver).filter((g) => isCountry(g.key)), { limit: 5, href: giverUrl })),
      box("Largest gifts", giftList([...counted].sort((a, b) => b.value2024 - a.value2024).slice(0, 3)))),
  );
}

start(async ({ gifts }) => {
  const data = await getJSON("data/presidents.json");
  const presidents = describe(data.presidents);
  const params = new URLSearchParams(location.search);
  let measure = MEASURES[params.get("measure")] ? params.get("measure") : "gifts";
  const staff = $("#staff");
  staff.checked = params.get("staff") === "yes";

  const buttons = Object.entries(MEASURES).map(([key, { label }]) =>
    el("button", { type: "button", value: key, onclick: () => { measure = key; draw(); } }, label));
  $("#measures").append(...buttons);
  $("#undated").textContent = data.undated ? ` ${plural(data.undated, "family gift")} with no usable date ${data.undated === 1 ? "is" : "are"} left out.` : "";
  for (const node of document.querySelectorAll(".floor")) node.textContent = `${money(data.floor)} in ${data.dollarYear} dollars`;

  const multiples = presidents.map((p) => ({
    president: p,
    plot: el("div", { class: "plot short" }),
  }));
  $("#years").append(...multiples.map(({ president: p, plot }) =>
    el("div", { class: "panel" }, el("h3", {}, p.label), plot)));

  function draw() {
    for (const p of presidents) {
      p.gifts = gifts.filter((g) =>
        (g.family === "core" || (staff.checked && g.family === "staff")) &&
        g.termYear && g.date >= p.start && (!p.end || g.date < p.end) && g.value2024 >= data.floor);
      p.counted = p.gifts.filter((g) => p.fullYears.includes(g.termYear));
    }
    const comparable = presidents.filter((p) => p.fullYears.length);
    buttons.forEach((button) => button.setAttribute("aria-pressed", String(button.value === measure)));
    dotChart($("#compare"), comparable, measure);
    const max = d3.max(comparable, (p) => d3.max(measured(p, measure), (d) => d.value)) || 1;
    for (const { president, plot } of multiples) yearsChart(plot, president, measure, max);
    $("#table").replaceChildren(table(comparable));
    $("#profiles").replaceChildren(...comparable.map(profile));
    const query = new URLSearchParams({
      ...(measure !== "gifts" && { measure }),
      ...(staff.checked && { staff: "yes" }),
    }).toString();
    history.replaceState(null, "", query ? `?${query}` : location.pathname);
  }
  staff.addEventListener("change", draw);
  draw();
});

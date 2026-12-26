import { $, count, el, formatDate, giverUrl, groupBy, money, plural, recipientLabel, recipientUrl, showGift, shortMoney, start, sum } from "./app.js";
import { trend } from "./charts.js";
import { applyFilters, KEYS, readFilters, toCSV, writeFilters } from "./filters.js";

const PAGE = 50;
const MENUS = {
  giver: ["Any giver", (g) => g.giver],
  region: ["Any region", (g) => g.region],
  group: ["Any office", (g) => g.group],
  type: ["Any type", (g) => g.types],
  kind: ["Both", (g) => g.kind],
  outcome: ["Any outcome", (g) => g.outcome],
};
const KIND_LABELS = { tangible: "Objects", travel: "Travel" };
const COLUMNS = {
  date: ["Received", (g) => g.date],
  gift: ["Gift", (g) => g.gift.toLowerCase()],
  giver: ["From", (g) => g.giver],
  recipient: ["To", (g) => recipientLabel(g)],
  type: ["Type", (g) => g.type],
  value: ["Value", (g) => g.value],
};
const DESCENDING_FIRST = new Set(["date", "value"]);

start(({ gifts, summary }) => {
  const form = $("#filters");
  let filters = readFilters();
  const params = new URLSearchParams(location.search);
  let sort = COLUMNS[params.get("sort")] ? params.get("sort") : "date";
  let ascending = params.has("sort") ? params.get("dir") === "asc" : false;
  let position = 0;
  let results = [];

  for (const key of KEYS) form.elements[key].value = filters[key];
  for (const key of ["from", "to"]) Object.assign(form.elements[key], { min: summary.firstYear, max: summary.lastYear });
  $("#recipient-names").append(...groupBy(gifts, (g) => g.recipients).map((g) => el("option", { value: g.key })));

  const redraw = trend($("#trend"), [], summary, { height: 220 });

  const heads = Object.entries(COLUMNS).map(([key, [label]]) =>
    el("th", { class: key === "value" && "num", "data-key": key },
      el("button", { type: "button", onclick: () => {
        ascending = sort === key ? !ascending : !DESCENDING_FIRST.has(key);
        sort = key;
        position = 0;
        update({ chart: false });
      } }, label)));
  $("#head").append(...heads);

  function drawMenus() {
    for (const [key, [any, keyOf]] of Object.entries(MENUS)) {
      // Count each option as if this menu were unset, so the numbers say what choosing it would show.
      const options = groupBy(applyFilters(gifts, filters, key), keyOf);
      if (filters[key] && !options.some((o) => o.key === filters[key])) options.push({ key: filters[key], items: [] });
      if (key === "giver") options.sort((a, b) => a.key.localeCompare(b.key));
      form.elements[key].replaceChildren(
        el("option", { value: "" }, any),
        ...options.map((o) => el("option", { value: o.key }, `${KIND_LABELS[o.key] ?? o.key} (${count(o.items.length)})`)),
      );
      form.elements[key].value = filters[key];
    }
  }

  function drawRows() {
    const shown = results.slice(position, position + PAGE);
    $("#rows").replaceChildren(
      ...shown.map((g) =>
        el("tr", {},
          el("td", { class: "date" }, formatDate(g.date)),
          el("td", {}, el("button", { class: "gift-link", type: "button", onclick: () => showGift(g) }, g.gift)),
          el("td", {}, el("a", { href: giverUrl(g.giver) }, g.giver)),
          el("td", {}, g.recipients.length
            ? g.recipients.flatMap((name, i) => [i ? " and " : "", el("a", { href: recipientUrl(name) }, name)])
            : recipientLabel(g)),
          el("td", {}, g.type),
          el("td", { class: "num" }, g.value == null ? "–" : money(g.value)))),
    );
    if (!shown.length) $("#rows").append(el("tr", {}, el("td", { colspan: 6 }, "No gifts match. Remove a filter to see more.")));
    $("#position").textContent = shown.length ? `${count(position + 1)}–${count(position + shown.length)} of ${count(results.length)}` : "";
    $("#previous").disabled = position === 0;
    $("#next").disabled = position + PAGE >= results.length;
  }

  function update({ chart = true } = {}) {
    const keyOf = COLUMNS[sort][1];
    results = applyFilters(gifts, filters).sort((a, b) => {
      const [x, y] = [keyOf(a), keyOf(b)];
      const [noX, noY] = [x == null || x === "", y == null || y === ""];
      if (noX || noY) return noX - noY; // blanks last, whichever way it's sorted
      return (x < y ? -1 : x > y ? 1 : 0) * (ascending ? 1 : -1);
    });
    for (const head of heads) {
      if (head.dataset.key === sort) head.setAttribute("aria-sort", ascending ? "ascending" : "descending");
      else head.removeAttribute("aria-sort");
      head.firstChild.textContent = COLUMNS[head.dataset.key][0] + (head.dataset.key === sort ? (ascending ? " ↑" : " ↓") : "");
    }
    $("#result").textContent = `${plural(results.length, "gift")} worth ${shortMoney(sum(results))}`;
    $("#clear").disabled = !KEYS.some((key) => filters[key]);
    $("#download").disabled = !results.length;
    writeFilters(filters, sort === "date" && !ascending ? {} : { sort, dir: ascending ? "asc" : "desc" });
    if (chart) { drawMenus(); redraw(results); }
    drawRows();
  }

  let timer;
  const changed = () => {
    filters = Object.fromEntries(KEYS.map((key) => [key, form.elements[key].value.trim()]));
    position = 0;
    update();
  };
  form.addEventListener("input", (event) => {
    clearTimeout(timer);
    timer = setTimeout(changed, event.target.tagName === "SELECT" ? 0 : 200);
  });
  form.addEventListener("submit", (event) => event.preventDefault());
  $("#clear").onclick = () => { for (const key of KEYS) form.elements[key].value = ""; changed(); };
  const turn = (by) => () => { position += by; drawRows(); $(".gifts").scrollIntoView({ block: "start" }); };
  $("#previous").onclick = turn(-PAGE);
  $("#next").onclick = turn(PAGE);
  $("#download").onclick = () => {
    // The BOM lets Excel read accented names correctly.
    const url = URL.createObjectURL(new Blob(["\ufeff" + toCSV(results)], { type: "text/csv" }));
    el("a", { href: url, download: "foreign-gifts.csv" }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  update();
});

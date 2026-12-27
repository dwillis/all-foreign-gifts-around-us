// The Givers and Recipients pages: a ranked list, or one giver's or person's profile.
import {
  $, count, el, exploreUrl, giftList, giverUrl, groupBy, median, money, plural, recipientUrl, shortMoney,
  start, sum, topByValue,
} from "./app.js";
import { barList, sparkline, trend } from "./charts.js";

const PAGES = {
  "givers.html": {
    param: "giver",
    keyOf: (g) => g.giver,
    url: giverUrl,
    filter: (giver) => ({ giver }),
    column: "Giver",
    counterpart: { title: "Top recipients", keyOf: (g) => g.recipients, url: recipientUrl },
    people: { title: "Named givers", keyOf: (g) => (g.donor ? g.donor.split("; ") : []) },
    list: { showGiver: false },
  },
  "recipients.html": {
    param: "name",
    keyOf: (g) => g.recipients,
    url: recipientUrl,
    filter: (recipient) => ({ recipient }),
    column: "Recipient",
    counterpart: { title: "Top givers", keyOf: (g) => g.giver, url: giverUrl },
    list: { showRecipient: false },
  },
};
const page = PAGES[document.body.dataset.page];

const panel = (title, ...content) => el("div", { class: "panel" }, el("h2", {}, title), ...content);

function profile(view, name, items, summary) {
  const value = sum(items);
  const mid = median(items.map((g) => g.value));
  const only = (type) => exploreUrl({ ...page.filter(name), type });
  const trendBox = el("div");
  document.title = `${name} | All Foreign Gifts Around Us`;
  view.replaceChildren(
    el("p", { class: "meta", style: "margin:0 0 0.5rem" }, el("a", { href: document.body.dataset.page }, `All ${page.column.toLowerCase()}s`)),
    el("h1", {}, name),
    el(
      "p",
      { class: "lede" },
      el("b", {}, plural(items.length, "gift")), " worth ", el("b", {}, shortMoney(value)),
      mid ? `. The typical one was valued at ${money(mid)}.` : ".",
    ),
    el("section", { class: "panel" }, el("h2", {}, "Gifts by year received"), trendBox),
    el(
      "section",
      { class: "columns" },
      panel(page.counterpart.title, barList(groupBy(items, page.counterpart.keyOf), { limit: 10, href: page.counterpart.url })),
      panel("Types of gift", barList(groupBy(items, (g) => g.type), { limit: 10, href: only })),
      page.people && groupBy(items, page.people.keyOf).length > 1
        ? panel(page.people.title, barList(groupBy(items, page.people.keyOf), { limit: 10, href: (q) => exploreUrl({ ...page.filter(name), q }) }))
        : null,
    ),
    el("section", { class: "panel" }, el("h2", {}, "Most valuable gifts"), giftList(topByValue(items, 8), page.list),
      el("p", { class: "more" }, el("a", { href: exploreUrl(page.filter(name)) }, `See all ${plural(items.length, "gift")}`))),
  );
  trend(trendBox, items, summary);
}

const SORTS = { gifts: ["Gifts", (g) => g.items.length], total: ["Total value", (g) => g.total], typical: ["Median value", (g) => g.median ?? 0] };

function ranking(view, gifts, summary) {
  let sort = "gifts";
  let group = new URLSearchParams(location.search).get("group") ?? "";
  let limit = 50;
  const body = el("tbody");
  const search = el("input", { type: "search", placeholder: "Find a name", "aria-label": "Find a name", style: "max-width:260px", oninput: () => draw() });
  const more = el("button", { class: "quiet", type: "button", onclick: () => { limit = Infinity; draw(); } }, "Show all");
  const heads = Object.entries(SORTS).map(([key, [label]]) =>
    el("th", { class: "num", "data-sort": key }, el("button", { type: "button", onclick: () => { sort = key; draw(); } }, label)));

  const isGivers = page.param === "giver";
  const choices = groupBy(gifts, (g) => (isGivers ? g.region : g.group)).map((g) => g.key);
  const chips = el("div", { class: "chips", role: "group", "aria-label": isGivers ? "Region" : "Office" },
    ["", ...choices].map((value) => el("button", { type: "button", value, onclick: () => { group = value; draw(); } }, value || "All")));

  function draw() {
    const pool = group ? gifts.filter((g) => (isGivers ? g.region : g.group) === group) : gifts;
    const text = search.value.trim().toLowerCase();
    const ranked = groupBy(pool, page.keyOf)
      .map((g) => ({ ...g, total: sum(g.items), median: median(g.items.map((i) => i.value)) }))
      .filter((g) => g.key.toLowerCase().includes(text))
      .sort((a, b) => SORTS[sort][1](b) - SORTS[sort][1](a));
    for (const head of heads) head.dataset.sort === sort ? head.setAttribute("aria-sort", "descending") : head.removeAttribute("aria-sort");
    for (const chip of chips.children) chip.setAttribute("aria-pressed", String(chip.value === group));
    body.replaceChildren(
      ...ranked.slice(0, limit).map((g) =>
        el("tr", {},
          el("td", {}, el("a", { href: page.url(g.key) }, g.key)),
          el("td", { class: "num" }, count(g.items.length)),
          el("td", { class: "num" }, g.total ? money(g.total) : "–"),
          el("td", { class: "num" }, g.median ? money(g.median) : "–"),
          el("td", {}, sparkline(g.items, summary, { width: 150, height: 26 })))),
    );
    if (!ranked.length) body.append(el("tr", {}, el("td", { colspan: 5 }, "No names match.")));
    more.hidden = ranked.length <= limit;
    more.textContent = `Show all ${count(ranked.length)}`;
  }

  view.append(
    chips,
    el("section", { class: "panel" },
      search,
      el("div", { class: "scroll", style: "margin-top:0.75rem" },
        el("table", { class: "ranked" },
          el("thead", {}, el("tr", {}, el("th", {}, page.column), heads, el("th", {}, `By year, ${summary.firstYear}–${summary.lastYear}`))),
          body)),
      el("p", { class: "note" }, "Year charts are each scaled to their own busiest year."),
      el("p", { class: "more" }, more)),
  );
  draw();
}

start(({ gifts, summary }) => {
  const view = $("#view");
  const name = new URLSearchParams(location.search).get(page.param);
  const items = name ? gifts.filter((g) => [page.keyOf(g)].flat().includes(name)) : [];
  if (items.length) return profile(view, name, items, summary);
  if (name) view.prepend(el("p", { class: "notice" }, `No gifts are listed for “${name}”. Here is everyone who has some.`));
  ranking(view, gifts, summary);
});

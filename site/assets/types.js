import { $, count, el, exploreUrl, groupBy, isCountry, plural, giverUrl, start } from "./app.js";
import { sparkline, valueRanges } from "./charts.js";

const COUNTRIES = 15;
const TYPES = 12;

start(({ gifts, summary }) => {
  const types = groupBy(gifts, (g) => g.type);
  const named = types.filter((t) => t.key !== "Other");

  $("#multiples").append(
    ...named.map(({ key, items }) =>
      el(
        "a",
        { class: "panel", href: exploreUrl({ type: key }) },
        el("h3", {}, key),
        el("p", { class: "meta", style: "margin:0.2rem 0 0.6rem" }, plural(items.length, "gift")),
        sparkline(items, summary, { width: 200, height: 56 }),
        el("div", { class: "years" }, el("span", {}, String(summary.firstYear)), el("span", {}, String(summary.lastYear))),
      ),
    ),
  );

  const columns = named.slice(0, TYPES).map((t) => t.key);
  const rows = groupBy(gifts, (g) => g.giver).filter((g) => isCountry(g.key)).slice(0, COUNTRIES);
  $("#heat").append(
    el(
      "table",
      { class: "heat" },
      el("thead", {}, el("tr", {}, el("th", {}, ""), columns.map((type) => el("th", { scope: "col" }, type)))),
      el(
        "tbody",
        {},
        rows.map(({ key: giver, items }) =>
          el(
            "tr",
            {},
            el("th", { scope: "row" }, el("a", { href: giverUrl(giver), style: "color:inherit" }, giver)),
            columns.map((type) => {
              const n = items.filter((g) => g.type === type).length;
              const share = n / items.length;
              const strength = Math.min(share / 0.4, 1);
              return el(
                "td",
                {},
                el(
                  "a",
                  {
                    href: exploreUrl({ giver, type }),
                    title: `${giver}: ${count(n)} of ${plural(items.length, "gift")}`,
                    class: strength > 0.8 && "strong",
                    style: `background:rgb(var(--heat) / ${(0.05 + strength * 0.95).toFixed(2)})`,
                  },
                  n ? `${Math.max(1, Math.round(share * 100))}%` : "–",
                ),
              );
            }),
          ),
        ),
      ),
    ),
  );
  valueRanges($("#ranges"), named);
});

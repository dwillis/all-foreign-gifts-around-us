import { $, count, exploreUrl, giverUrl, groupBy, isCountry, recipientUrl, shortMoney, start } from "./app.js";
import { barList, trend } from "./charts.js";
import { card } from "./cards.js";

start(({ gifts, summary, unusual, byId }) => {
  $("#lede").innerHTML =
    `Federal employees must report gifts from foreign governments above a set value. ` +
    `This site makes <b>${count(summary.gifts)} reports</b> searchable: gifts worth <b>${shortMoney(summary.totalValue)}</b> ` +
    `from <b>${count(summary.countries)} countries</b>, received from ${summary.firstYear} to ${summary.lastYear}.`;
  trend($("#trend"), gifts, summary);
  $("#givers").append(barList(groupBy(gifts, (g) => g.giver).filter((g) => isCountry(g.key)), { limit: 8, href: giverUrl }));
  $("#recipients").append(barList(groupBy(gifts, (g) => g.recipients), { limit: 8, href: recipientUrl }));
  $("#types").append(barList(groupBy(gifts, (g) => g.type), { limit: 8, href: (type) => exploreUrl({ type }) }));

  // A different handful each visit, drawn from the hand-picked list.
  const picks = unusual.filter((entry) => entry.reasons[0][0] === "Hand-picked");
  const chosen = picks.map((entry) => [Math.random(), entry])
    .sort((a, b) => a[0] - b[0])
    .filter(([, entry], i, all) => all.findIndex(([, other]) => other.reasons[0][1] === entry.reasons[0][1]) === i)
    .slice(0, 3);
  $("#unusual").append(...chosen.map(([, entry]) => card(entry, byId.get(entry.id))));
});

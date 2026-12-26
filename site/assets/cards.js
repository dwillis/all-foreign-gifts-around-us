import { el, formatDate, giverPhrase, money, recipientPhrase, showGift } from "./app.js";

/** One unusual gift: why it's here, what it is, and who was involved. */
export const card = (entry, gift) =>
  el(
    "article",
    { class: "panel card" },
    el("h3", {}, entry.reasons[0][1]),
    el("button", { class: "gift-link", onclick: () => showGift(gift) }, gift.gift),
    el("p", { class: "meta" }, [money(gift.value), `from ${giverPhrase(gift)} to ${recipientPhrase(gift)}`, formatDate(gift.date)].join(" · ")),
    el("ul", { class: "tags" }, entry.reasons.map(([tag, why]) => el("li", { title: why }, tag))),
  );

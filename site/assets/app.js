// Shared by every page: loading the data, formatting, and rendering a gift.

const FALLBACK_GIVER = {
  withheld: "Identity withheld",
  international: "International organizations",
  unknown: "Not identified",
};

export const $ = (selector, root = document) => root.querySelector(selector);

/** Build an element: el("a", {href, class}, child, "text"). Text is never parsed as HTML. */
export function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value == null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat().filter((child) => child != null && child !== false));
  return node;
}

export const getJSON = async (path) => {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
};

export async function load() {
  const [table, summary, unusual] = await Promise.all(
    ["data/gifts.json", "data/summary.json", "data/unusual.json"].map(getJSON),
  );
  const gifts = table.rows.map((row) => {
    const gift = Object.fromEntries(table.fields.map((field, i) => [field, row[i]]));
    gift.giver = gift.country || FALLBACK_GIVER[gift.donorType];
    gift.recipients = gift.recipient ? gift.recipient.split("; ") : [];
    gift.types = gift.otherTypes ? [gift.type, ...gift.otherTypes.split("; ")] : [gift.type];
    return gift;
  });
  return { gifts, summary, unusual, byId: new Map(gifts.map((gift) => [gift.id, gift])) };
}

/** Run a page's main function, and say so on the page if the data can't be loaded. */
export async function start(main) {
  const page = document.body.dataset.page;
  document.querySelector(`nav a[href="${page}"]`)?.setAttribute("aria-current", "page");
  try {
    await main(await load());
    document.body.classList.add("ready");
  } catch (error) {
    console.error(error);
    $("main").prepend(
      el("p", { class: "notice", role: "alert" }, "The gift data could not be loaded. Try reloading the page."),
    );
  }
}

export const isCountry = (giver) => !Object.values(FALLBACK_GIVER).includes(giver);

export const count = (n) => n.toLocaleString("en-US");
export const plural = (n, word) => `${count(n)} ${word}${n === 1 ? "" : "s"}`;
export const money = (n) => (n == null ? "Not stated" : `$${Math.round(n).toLocaleString("en-US")}`);
export const shortMoney = (n) =>
  n >= 1e6 ? `$${(n / 1e6).toFixed(1)} million` : n >= 1e4 ? `$${Math.round(n / 1e3)}K` : money(n);

const MONTHS = ["Jan.", "Feb.", "March", "April", "May", "June", "July", "Aug.", "Sept.", "Oct.", "Nov.", "Dec."];
export function formatDate(date) {
  if (!date) return "Undated";
  const [year, month, day] = date.split("-").map(Number);
  if (!month) return String(year);
  return day ? `${MONTHS[month - 1]} ${day}, ${year}` : `${MONTHS[month - 1]} ${year}`;
}

export const sum = (gifts) => gifts.reduce((total, gift) => total + (gift.value || 0), 0);

export function median(values) {
  const sorted = values.filter((v) => v != null).sort((a, b) => a - b);
  if (!sorted.length) return null;
  const middle = sorted.length >> 1;
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

/** Group gifts by key(s): a gift with two recipients counts under both. Largest first. */
export function groupBy(gifts, keysOf) {
  const groups = new Map();
  for (const gift of gifts) {
    for (const key of [keysOf(gift)].flat()) {
      if (!key) continue;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(gift);
    }
  }
  return [...groups].map(([key, items]) => ({ key, items })).sort((a, b) => b.items.length - a.items.length);
}

export const exploreUrl = (filters) => `explore.html?${new URLSearchParams(filters)}`;
export const giverUrl = (giver) => `givers.html?${new URLSearchParams({ giver })}`;
export const recipientUrl = (name) => `recipients.html?${new URLSearchParams({ name })}`;

export const recipientLabel = (gift) =>
  gift.recipients.length ? gift.recipients.join(" and ") : gift.group === "Unnamed employee" ? "Unnamed employee" : gift.recipientPrinted;

// The same names, worded to read inside a sentence.
const PHRASES = {
  withheld: "an undisclosed giver",
  international: "an international organization",
  unknown: "an unidentified giver",
};
export const giverPhrase = (gift) => gift.country || gift.donor || PHRASES[gift.donorType];
export const recipientPhrase = (gift) => {
  const label = recipientLabel(gift);
  return label === "Unnamed employee" ? "an unnamed employee" : label;
};

/** Open the full record for a gift, including the text exactly as printed. */
export function showGift(gift) {
  let dialog = $("#gift-dialog");
  if (!dialog) {
    dialog = el("dialog", { id: "gift-dialog", "aria-labelledby": "gift-title" });
    dialog.addEventListener("click", (event) => event.target === dialog && dialog.close());
    document.body.append(dialog);
  }
  const field = (label, ...value) => [el("dt", {}, label), el("dd", {}, ...value)];
  dialog.replaceChildren(
    el("form", { method: "dialog" }, el("button", { class: "quiet close" }, "Close")),
    el("p", { class: "meta" }, `${formatDate(gift.date)} · ${gift.type}`),
    el("h2", { id: "gift-title" }, gift.gift),
    el(
      "dl",
      {},
      field("Estimated value", money(gift.value)),
      field("From", el("a", { href: giverUrl(gift.giver) }, gift.giver), gift.donor ? `, ${gift.donor}` : ""),
      field(
        "To",
        ...(gift.recipients.length
          ? gift.recipients.flatMap((name, i) => [i ? " and " : "", el("a", { href: recipientUrl(name) }, name)])
          : [recipientLabel(gift)]),
        ` (${gift.group})`,
      ),
      field("What happened to it", gift.outcomePrinted || "Not stated"),
    ),
    el("h3", {}, "As printed in the Federal Register"),
    ...gift.sources.map(([document, url, page]) =>
      el("p", { class: "printed" }, el("a", { href: `${url}#page=${page}` }, `Notice ${document}, PDF page ${page}`)),
    ),
    el("p", { class: "printed" }, el("b", {}, "Recipient: "), gift.recipientPrinted || "Blank"),
    el("p", { class: "printed" }, el("b", {}, "Donor: "), gift.donorPrinted || "Blank"),
  );
  dialog.showModal();
}

/** A compact clickable list of gifts, e.g. the most valuable ones. */
export const giftList = (gifts, { showGiver = true, showRecipient = true } = {}) =>
  el(
    "ol",
    { class: "gift-list" },
    gifts.map((gift) =>
      el(
        "li",
        {},
        el("button", { class: "gift-link", onclick: () => showGift(gift) }, gift.gift),
        el(
          "span",
          { class: "meta" },
          [
            money(gift.value),
            showGiver && `from ${giverPhrase(gift)}`,
            showRecipient && `to ${recipientPhrase(gift)}`,
            formatDate(gift.date),
          ]
            .filter(Boolean)
            .join(" · "),
        ),
      ),
    ),
  );

export const topByValue = (gifts, n) =>
  gifts
    .filter((gift) => gift.value)
    .sort((a, b) => b.value - a.value)
    .slice(0, n);

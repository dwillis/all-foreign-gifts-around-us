// Filter state for the Explore page. The URL query string is the single source of truth.

export const KEYS = ["q", "giver", "region", "recipient", "group", "type", "kind", "outcome", "from", "to", "min", "max"];

export function readFilters(search = location.search) {
  const params = new URLSearchParams(search);
  return Object.fromEntries(KEYS.map((key) => [key, params.get(key) ?? ""]));
}

export function writeFilters(filters, extra = {}) {
  const entries = Object.entries({ ...filters, ...extra }).filter(([, value]) => value !== "" && value != null);
  const query = new URLSearchParams(entries).toString();
  history.replaceState(null, "", query ? `?${query}` : location.pathname);
}

const number = (text) => (text === "" || Number.isNaN(+text) ? null : +text);

const TESTS = {
  giver: (gift, value) => gift.giver === value,
  region: (gift, value) => gift.region === value,
  group: (gift, value) => gift.group === value,
  type: (gift, value) => gift.types.includes(value),
  kind: (gift, value) => gift.kind === value,
  outcome: (gift, value) => gift.outcome === value,
  from: (gift, value) => number(value) == null || (gift.year != null && gift.year >= number(value)),
  to: (gift, value) => number(value) == null || (gift.year != null && gift.year <= number(value)),
  min: (gift, value) => number(value) == null || (gift.value != null && gift.value >= number(value)),
  max: (gift, value) => number(value) == null || (gift.value != null && gift.value <= number(value)),
};

const searchable = new WeakMap();
function textOf(gift) {
  if (!searchable.has(gift)) {
    const parts = [gift.gift, gift.giver, gift.donor, gift.donorPrinted, gift.recipient, gift.recipientPrinted, gift.type];
    searchable.set(gift, parts.join(" ").toLowerCase());
  }
  return searchable.get(gift);
}

/** Apply every filter except `skip`, which lets a menu count its own alternatives. */
export function applyFilters(gifts, filters, skip) {
  const words = skip === "q" ? [] : filters.q.toLowerCase().split(/\s+/).filter(Boolean);
  const active = Object.entries(TESTS).filter(([key]) => key !== skip && filters[key]);
  // A complete name means that person only; anything else matches part of a name.
  const name = skip === "recipient" ? "" : filters.recipient.toLowerCase();
  const complete = name && gifts.some((gift) => gift.recipients.some((r) => r.toLowerCase() === name));
  const isRecipient = (gift) =>
    !name || gift.recipients.some((r) => (complete ? r.toLowerCase() === name : r.toLowerCase().includes(name)));
  return gifts.filter(
    (gift) => isRecipient(gift) && active.every(([key, test]) => test(gift, filters[key])) && words.every((word) => textOf(gift).includes(word)),
  );
}

export function toCSV(gifts) {
  const columns = {
    date: "date", gift: "gift", type: "type", estimated_value: "value", giver: "giver", donor: "donor",
    recipient: "recipient", recipient_group: "group", outcome: "outcome", printed_recipient: "recipientPrinted",
    printed_donor: "donorPrinted", printed_disposition: "outcomePrinted",
  };
  const cell = (value) => {
    const text = String(value ?? "");
    return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  };
  const lines = gifts.map((gift) => Object.values(columns).map((field) => cell(gift[field])).join(","));
  return [Object.keys(columns).join(","), ...lines].join("\r\n");
}

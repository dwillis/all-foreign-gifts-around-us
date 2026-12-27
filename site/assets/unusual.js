import { $, count, el, plural, start } from "./app.js";
import { card } from "./cards.js";

const PAGE = 24;

start(({ unusual, byId }) => {
  const tags = new Map();
  for (const { reasons } of unusual) for (const [tag] of reasons) tags.set(tag, (tags.get(tag) ?? 0) + 1);

  let reason = new URLSearchParams(location.search).get("reason") ?? "";
  if (!tags.has(reason)) reason = "";
  let order = [...unusual];
  let shown = PAGE;

  const draw = () => {
    const matches = order
      .filter((entry) => !reason || entry.reasons.some(([tag]) => tag === reason))
      // Lead with the reason being browsed.
      .map((entry) => (reason ? { ...entry, reasons: [...entry.reasons].sort((a, b) => (b[0] === reason) - (a[0] === reason)) } : entry));
    $("#cards").replaceChildren(...matches.slice(0, shown).map((entry) => card(entry, byId.get(entry.id))));
    $("#shown").textContent = `Showing ${count(Math.min(shown, matches.length))} of ${plural(matches.length, "gift")}`;
    $("#more").hidden = shown >= matches.length;
    for (const button of $("#reasons").children) button.setAttribute("aria-pressed", String(button.value === reason));
    history.replaceState(null, "", reason ? `?${new URLSearchParams({ reason })}` : location.pathname);
  };

  const choose = (value) => () => { reason = value; shown = PAGE; draw(); };
  $("#reasons").append(
    el("button", { type: "button", value: "", onclick: choose("") }, "All"),
    ...[...tags].sort((a, b) => b[1] - a[1]).map(([tag, n]) =>
      el("button", { type: "button", value: tag, onclick: choose(tag) }, `${tag} (${count(n)})`)),
  );
  $("#more").onclick = () => { shown += PAGE; draw(); };
  $("#shuffle").onclick = () => {
    order = order.map((entry) => [Math.random(), entry]).sort((a, b) => a[0] - b[0]).map(([, entry]) => entry);
    shown = PAGE;
    draw();
  };
  draw();
});

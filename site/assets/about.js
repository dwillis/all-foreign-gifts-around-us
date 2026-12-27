import { $, count, start } from "./app.js";

start(({ gifts, summary }) => {
  $("#withheld").textContent = count(gifts.filter((g) => g.donorType === "withheld").length);
  $("#how-typed").append(
    summary.classifiedByLLM
      ? ` A language model read each description, and rules sorted travel and anything it missed. Some will be wrong.`
      : ` Rules look for words such as “watch” or “rug” in the description. Some will be wrong.`,
  );
  if (summary.duplicates) $("#duplicates").append(` That removes ${count(summary.duplicates)} repeat listings that could be identified.`);
  const absolute = (path) => new URL(path, location.href).href;
  $("#datasette").href =
    "https://lite.datasette.io/?" +
    new URLSearchParams({ url: absolute("data/gifts.db"), metadata: absolute("metadata.json") }) + "#/gifts/gifts";
});

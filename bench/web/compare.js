// The filters on the first page. What is chosen stands in the address, after the #, so a link shows the same view.
if (document.getElementById("versus")) {
  const { setups, strengths, domains, levels, words } = JSON.parse(document.getElementById("data").textContent);
  const $ = (id) => document.getElementById(id);
  const make = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const columns = [...document.querySelectorAll("#versus [data-key]")].map((th, i) => ({ ...th.dataset, at: i + 1 }));
  const rows = [...document.querySelectorAll("#versus tbody tr")];
  const services = [...document.querySelectorAll("#hosted tr:is([data-setup], [data-hosted])")];
  const value = (row, key) => {
    const text = row.cells[columns.find((c) => c.key === key).at].dataset.value;
    return text === "" ? null : Number(text);
  };
  for (const row of rows) {
    const setup = setups[row.dataset.setup];
    setup.chats = value(row, "chats");
    setup.month = value(row, "month");
  }
  let domain = domains[0][0];
  const all = (key) => [...new Set(Object.values(setups).map((s) => s[key]).filter((v) => v !== null))]
    .sort((a, b) => (typeof a === "number" ? a - b : a.localeCompare(b, "en", { numeric: true })));

  // ---- what can be chosen ----

  const pick = (key, label, meaning) => ({
    key, label, meaning, many: true, options: all(key).map((v) => [v, v]),
    useful: new Set(Object.values(setups).map((s) => s[key])).size > 1,
    fits: (setup, chosen) => chosen.includes(setup[key]),
  });
  const chats = all("chats").slice(1), costs = all("month");
  const ceilings = [100, 250, 500, 750, 1000, 1500, 2000, 3000, 5000, 10000, 20000, 50000]
    .filter((limit) => limit >= costs[0] && limit < costs.at(-1));
  const filters = [
    pick("region", "Servers and provider in", words.sovereign),
    pick("maker", "Model made in", words.maker),
    pick("model", "Model"),
    pick("gpu", "GPU"),
    {
      key: "chats", label: "Chats at once", meaning: words.crowd, useful: chats.length > 0,
      options: [["", "Any number"], ...chats.map((n) => [String(n), `${n} or more`])],
      fits: (setup, [least]) => setup.chats !== null && setup.chats >= Number(least),
    },
    {
      key: "month", label: "Cost a month", meaning: words.month, useful: ceilings.length > 0,
      options: [["", "Any cost"], ...ceilings.map((n) => [String(n), `$${n.toLocaleString("en-US")} at most`])],
      fits: (setup, [most]) => setup.month <= Number(most),
    },
  ].filter((f) => f.useful);
  // The first domain has no value of its own, so that it stays out of the address.
  const field = { key: "in", label: "Strength in", meaning: words.strength, options: domains.map(([key, text], i) => [i ? key : "", text]) };
  const least = {
    key: "least", label: "At least as strong as", meaning: words.least, options: [],
    // Within its margin of error is strong enough, and a model without a score is unknown, not weak.
    fits: (slug, [name]) => {
      const { high } = strengths[slug][domain];
      return high === null || high >= levels[domain].find((level) => level[0] === name)[1];
    },
  };
  const sort = { key: "sort", label: "Best first by", options: [["", "Not sorted"], ...columns.map((c) => [c.key, c.label])] };

  const title = (f) => (f.meaning ? explain(f.label, f.meaning) : f.label);
  for (const f of [field, least, ...filters, sort]) {
    if (f.many) {
      const boxes = f.options.map(([v, text]) =>
        make("label", {}, make("input", { type: "checkbox", name: f.key, value: v }), make("span", {}, text)));
      $("choices").append(make("fieldset", {}, make("legend", {}, title(f)), ...boxes));
    } else {
      const select = make("select", { name: f.key, ariaLabel: f.label },
        ...f.options.map(([v, text]) => make("option", { value: v }, text)));
      $("choices").append(make("div", { className: "pick" }, make("span", {}, title(f)), select));
    }
  }

  // ---- strength ----

  function put(row, at, number, text, note) {
    const cell = row.cells[at];
    cell.dataset.value = number ?? "";
    cell.querySelector("span").textContent = text;
    cell.querySelector("small").textContent = note;
  }

  // The scales of two domains can't be compared, so a new domain brings its own numbers and its own levels.
  function measure() {
    const field = $("choices").elements.in, select = $("choices").elements.least, before = select.value;
    domain = field.value || domains[0][0];
    $("domain").textContent = field.selectedOptions[0].text;
    const known = levels[domain].map(([name]) =>
      make("option", { value: name }, name));
    select.replaceChildren(make("option", { value: "" }, "Any strength"), ...known);
    select.value = before;
    if (select.selectedIndex < 0) select.value = ""; // that model has no score here
    const compared = Object.values(strengths).some((s) => s[domain].worth !== null);
    $("votes").hidden = !compared;
    $("novotes").hidden = compared;
    for (const row of [...rows, ...services]) {
      const s = strengths[row.dataset.setup ?? row.dataset.hosted][domain];
      put(row, row.cells.length - 2, s.score, s.text, s.note);
      put(row, row.cells.length - 1, s.worth, s.price, "");
    }
  }

  // ---- show it ----

  function chosen() {
    const form = new FormData($("choices"));
    return new URLSearchParams([...form].filter(([, v]) => v !== ""));
  }

  function show() {
    measure();
    const choices = chosen();
    const active = filters.filter((f) => choices.has(f.key));
    const strong = (slug) => !choices.has("least") || least.fits(slug, choices.getAll("least"));
    const fits = (slug) => strong(slug) && active.every((f) => f.fits(setups[slug], choices.getAll(f.key)));
    for (const node of document.querySelectorAll("[data-setup]")) node.hidden = !fits(node.dataset.setup);
    for (const row of services) if (row.dataset.hosted) row.hidden = !strong(row.dataset.hosted);
    for (const row of document.querySelectorAll("#hosted .group")) row.hidden = !services.some((s) => !s.hidden && s.parentNode === row.parentNode);
    const shown = rows.filter((row) => !row.hidden);

    const by = columns.find((c) => c.key === choices.get("sort"));
    const order = [...rows]; // the order of the page, which a stable sort keeps for equal values
    if (by) {
      const sign = by.best === "max" ? -1 : 1;
      const missing = (row) => value(row, by.key) === null; // not measured goes last
      order.sort((a, b) => missing(a) - missing(b) || (missing(a) ? 0 : sign * (value(a, by.key) - value(b, by.key))));
    }
    document.querySelector("#versus tbody").append(...order);
    const cards = document.querySelector(".cards");
    cards.append(...order.map((row) => cards.querySelector(`[data-setup="${CSS.escape(row.dataset.setup)}"]`)));

    for (const c of columns) {
      for (const row of rows) row.cells[c.at].querySelector("b")?.remove();
      const judged = c.gaps ? shown.filter((row) => value(row, c.key) !== null) : shown;
      const known = judged.map((row) => value(row, c.key));
      const text = (row) => row.cells[c.at].querySelector("span").textContent;
      if (c.key === "strength" || known.includes(null) || new Set(judged.map(text)).size < 2) continue;
      const best = text(judged[known.indexOf(Math[c.best](...known))]); // as shown, so equal texts are equally good
      for (const row of judged) if (text(row) === best) row.cells[c.at].append(make("b", { className: "good" }, "✓ best"));
    }
    $("versus").hidden = !shown.length;
    const unknown = choices.has("least") ? shown.filter((row) => value(row, "strength") === null).length : 0;
    $("count").textContent = shown.length ? `${shown.length} of ${rows.length} setups` + (unknown ? `, ${unknown} with unknown strength` : "") : "No setup fits all of these. Remove a filter to see more.";
    $("reset").hidden = !choices.size;
    $("share").textContent = "Copy a link to this view";
    return choices;
  }

  function read() {
    const wanted = new URLSearchParams(location.hash.slice(1));
    for (const input of $("choices").elements) {
      if (input.type === "checkbox") input.checked = wanted.getAll(input.name).includes(input.value);
      else if (input.tagName === "SELECT") {
        input.value = wanted.get(input.name) ?? "";
        if (input.selectedIndex < 0) input.value = ""; // a choice that no longer exists
        if (input.name === "in") measure(); // the levels to choose from depend on it
      }
    }
    if (show().size) $("filters").open = true;
  }

  $("choices").addEventListener("change", () => {
    const choices = show();
    history.replaceState(null, "", choices.size ? `#${choices}` : location.pathname + location.search);
  });
  $("choices").addEventListener("submit", (event) => event.preventDefault());
  $("reset").addEventListener("click", () => {
    history.replaceState(null, "", location.pathname + location.search);
    read();
    $("filters").querySelector("summary").focus(); // the button is gone, so the keyboard needs another place
  });
  $("share").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(location.href);
      $("share").textContent = "Copied";
    } catch {
      $("share").textContent = "Copy it from the address bar";
    }
  });
  addEventListener("hashchange", read);
  $("filters").hidden = $("after").hidden = false;
  $("filters").open = innerWidth > 820; // on a phone, the results come first
  read();
}

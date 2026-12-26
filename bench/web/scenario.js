// One scenario: reads the reader's numbers, asks plan.js for the options, and says the answer in words.
// The numbers stand in the address, after the #, so a link shows the same answer.
{
  const data = JSON.parse(document.getElementById("data").textContent), { scenario: id, words } = data, s = data.scenarios[id];
  const $ = (id) => document.getElementById(id);
  const make = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const number = (n) => n.toLocaleString("en-US", { maximumFractionDigits: n < 100 ? 1 : 0 });
  const plain = (text) => Number(String(text).replace(/[^\d.]/g, ""));
  const defaults = Plan.defaults(s);
  let v = structuredClone(defaults);

  // ---- what can be changed ----

  const levels = data.levels[s.domain];
  $("need").append(...levels.map(([name]) => make("option", { value: name }, name)));
  for (const [key, input] of Object.entries(s.inputs).filter(([, input]) => input.more)) {
    const field = make("input", { id: key, name: key, inputMode: "decimal", autocomplete: "off" });
    $("extra").append(make("p", { className: "pick" }, make("label", { htmlFor: key }, input.label), " ", field));
  }
  const cells = s.jobs.map((job, i) => {
    const row = make("tr", {}, make("th", { className: "name" }, job.name), make("td"));
    const fields = ["new", "again", "out"].map((key) => {
      const field = make("input", { name: `${i}-${key}`, inputMode: "decimal", autocomplete: "off", ariaLabel: `${job.name}: ${key}` });
      row.append(make("td", {}, field));
      return [key, field];
    });
    $("jobs").append(row);
    return { row, fields, reason: $("reasons").appendChild(make("p", { className: "note" })) };
  });
  for (const input of Object.values(s.inputs)) {
    if (input.guess) $("reasons").append(make("p", { className: "note" }, make("b", {}, `${input.label}: `), input.guess));
  }

  // ---- say it ----

  const reads = (o) => o.kind === "hosted"
    ? `${o.seller} receives ${s.text}`
    : `No AI company receives ${s.text}. ${o.seller} still owns the server and could look. Full privacy needs a machine you own, which we have not tested`;
  const days = (o, servers = 1) => number(Math.max(1, Math.round(o.days / servers)));
  const like = (o) => o.strength[s.domain]?.like;

  // The offers of the first row, line by line: a label, the word that explains it, and what it is for one offer.
  function lines(o) {
    const { amount, per } = Plan.price(o, s), busy = o.kind === "own" && o.hours / o.servers / data.hours * 100;
    const share = busy && (busy < 1 ? "less than 1" : number(Math.round(Math.min(100, busy))));
    return [
      ["What it is", null, Plan.name(o), warning(o)],
      ["Cost", "calculated", amount, per],
      ["Strength", null, like(o) ? `${like(o)[0].toUpperCase()}${like(o).slice(1)}` : "Not known", like(o) ? `at ${s.work}` : ""],
      ...(s.period === "job" ? [["Time", "calculated", o.kind === "own" ? `About ${days(o)} days` : "Not measured",
        o.kind === "own" ? `day and night, or ${days(o, 2)} with two servers for the same price` : "we test only servers we rent"]] : []),
      ...(s.waits ? [["First word of an answer", "first", o.kind === "own" ? `After ${o.speed.first.toFixed(1)} s` : "Not measured",
        o.kind === "own" ? "measured with one person asking" : "we test only servers we rent"]] : []),
      ...(s.period === "month" ? [["What you pay for", null, o.kind === "own" ? "The whole server" : "Only what you use",
        o.kind === "own" ? `day and night, although it is busy ${share}% of the time` : "you share servers with others"]] : []),
      ["Who can read it?", "reads", o.kind === "hosted" ? o.seller : `You and ${o.seller}`, `${reads(o)}.`],
      ["What you look after", "looks", o.kind === "hosted" ? "Very little" : "A server", o.look_after.toLowerCase()],
    ];
  }

  function offers({ own, service }) {
    const [left, right] = [service, own].map((o) => o && lines(o));
    const cell = (line) => make("td", {}, line ? make("b", {}, line[2]) : "Not known yet", make("small", {}, line?.[3] ?? ""));
    return (left ?? right).map(([label, word], i) =>
      make("tr", {}, make("th", { className: "name" }, word ? explain(label, words[word]) : label), cell(left?.[i]), cell(right?.[i])));
  }

  function maker({ own, service }) {
    const o = [own, service].find((x) => x?.maker);
    if (!o) return "";
    const lab = o.maker.split(", ")[0];
    return `${o.model} is an open model made by ${o.maker}: anyone can download it. It runs on the servers of ${o.seller}, so using it sends nothing to ${lab}.`;
  }

  // The sum behind the price of the service, so that anyone can check it.
  function sum(o) {
    const tokens = Plan.tokens(s, v), names = { new: "New text", again: "Text it reads again", out: "Text it writes" };
    const usd = (n) => `$${n.toLocaleString("en-US", { minimumFractionDigits: n < 100 ? 2 : 0, maximumFractionDigits: n < 100 ? 2 : 0 })}`;
    const row = (key) => make("tr", {}, make("th", { className: "name" }, names[key]), make("td", {}, number(tokens[key] / 1e6)),
      make("td", {}, usd(o.parts[key] / tokens[key] * 1e6)), make("td", {}, usd(o.parts[key])));
    return [...Object.keys(names).filter((key) => tokens[key]).map(row),
      make("tr", {}, make("th", { className: "name" }, "Together"), make("td"), make("td"), make("td", {}, make("b", {}, usd(o.cost))))];
  }

  // Why some services have a price from ... to ...
  function range(all) {
    const seen = all.filter((o) => o.over && o.least < o.cost);
    const names = [...new Set(seen.map((o) => `${o.model} above ${o.over.toLocaleString("en-US")} tokens`))];
    return names.length ? `Some services charge more for a long request: ${names.join(", ")}. Nobody published how long the requests of this work are, so we show the price for only short requests and for only long ones.` : "";
  }

  const basis = () => s.basis.replace(/\{(\w+)\}/g, (_, key) => number(v[key]));

  function warning(o) {
    const out = [];
    if (o.strong === false) out.push(`Clearly weaker than ${v.need}, so expect more mistakes${s.extra ? " and more repairs" : ""}.`);
    if (o.strong === null) out.push("Nobody we may quote has scored this model, so we don't know if it is strong enough.");
    if (o.kind === "own" && !o.tested) out.push(`We have not tested this at ${o.seller} yet. The speed comes from the same model and graphics card at another company${o.same_engine ? "" : ", with other server software"}.`);
    return out.join(" ");
  }

  function show() {
    const found = Plan.conclusion(data, s, v), { pick, service, all } = found;
    $("answer").replaceChildren(conclusionRow(data, s, v));
    $("basis").textContent = basis();
    $("offers").tBodies[0].replaceChildren(...offers(found));
    $("maker").textContent = maker(found);
    $("summed").textContent = service ? service.model : "";
    $("sum").tBodies[0].replaceChildren(...(service ? sum(service) : []));
    $("range").textContent = range(all);

    s.jobs.forEach((job, i) => {
      const each = Plan.each(s, v, i);
      cells[i].row.cells[1].textContent = `${number(Plan.count(s, v, i))} times`;
      for (const [key, field] of cells[i].fields) if (field !== document.activeElement) field.value = number(each[key]);
      cells[i].reason.replaceChildren(make("b", {}, `${job.name}: `), job.why);
    });
    $("speeds").replaceChildren(...all.filter((o) => o.kind === "own").map((o) => make("tr", {},
      make("th", { className: "name" }, `${o.model}, ${o.precision}, ${o.gpu} at ${o.seller}`),
      ...[o.speed.read, o.speed.again, s.waits ? o.speed.write_waiting : o.speed.write].map((n) => make("td", {}, number(Math.round(n)))),
      make("td", {}, make("a", { href: `../${o.report}/index.html` }, o.tested ? "Our test" : "Our test at another company")))));
    $("all").tBodies[0].replaceChildren(...all.map((o) => {
      const fit = !o.home ? `Not in ${s.country}, or not confirmed` : o.strong ? "Yes" : o.strong === null ? "No score, so unknown" : "Weaker than you ask for";
      return make("tr", {}, make("th", { className: "name" }, `${o.model}${o.kind === "own" ? `, ${o.precision}` : ""}`,
        make("small", {}, o.kind === "own" ? `${o.servers} rented ${o.gpu} server${o.servers > 1 ? "s" : ""} at ${o.seller}` : `Run by ${o.seller}`)),
      make("td", {}, Plan.price(o, s).amount.replace(/^(About|At least) /, ""), Plan.minimum(o, s) ? make("small", {}, s.extra) : ""), make("td", {}, like(o) ?? "no score yet"),
      make("td", {}, o === pick ? make("b", { className: "good" }, "✓ Our answer") : fit));
    }));
  }

  // ---- read and keep the reader's numbers ----

  const fields = () => [...document.querySelectorAll("#ask [name], #extra [name], #need")];

  function fill() {
    for (const field of fields()) field.value = s.inputs[field.name] ? number(v[field.name]) : v[field.name];
  }

  function keep() {
    const out = new URLSearchParams();
    for (const { name } of fields()) if (v[name] !== defaults[name]) out.set(name, v[name]);
    v.jobs.forEach((job, i) => Object.entries(job).forEach(([key, n]) => out.set(`${i}-${key}`, n)));
    try { history.replaceState(null, "", out.size ? `#${out}` : location.pathname + location.search); } catch { /* a preview may refuse */ }
  }

  function set(name, text) {
    const [i, key] = name.split("-"), input = s.inputs[name];
    if (key) {
      if (v.jobs[i] && ["new", "again", "out"].includes(key) && text !== "") v.jobs[i][key] = plain(text);
    } else if (input) v[name] = Math.min(input.max, Math.max(input.min, plain(text) || input.min));
    else if (name === "need" && levels.some(([n]) => n === text)) v.need = text;
  }

  function read() {
    v = structuredClone(defaults);
    for (const [name, text] of new URLSearchParams(location.hash.slice(1))) set(name, text);
    fill();
    show();
  }

  for (const form of [$("ask"), $("more")]) {
    form.addEventListener("submit", (event) => event.preventDefault());
    form.addEventListener("change", ({ target }) => {
      set(target.name, target.value);
      target.blur();
      fill();
      show();
      keep();
    });
  }
  $("reset").addEventListener("click", () => {
    v = structuredClone(defaults);
    fill();
    show();
    keep();
  });
  addEventListener("hashchange", read);
  read();
}

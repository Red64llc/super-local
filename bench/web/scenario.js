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

  function facts(o) {
    const { amount, per } = Plan.price(o, s), rows = [["Cost", "calculated", amount, per]];
    if (o.kind === "own" && s.period === "job") {
      rows.push(["Time", "calculated", `About ${days(o)} days`, `day and night, or ${days(o, 2)} with two servers for the same price`]);
    } else if (o.kind === "own" && s.waits) {
      rows.push(["First word of an answer", "first", `After ${o.speed.first.toFixed(1)} s`, "measured with one person asking"]);
    } else if (o.kind === "own") {
      rows.push(["How busy it is", "calculated", `${number(Math.min(100, o.hours / o.servers / data.hours * 100))}% of the time`, "you pay for all of it"]);
    } else rows.push(["Speed", null, "Not measured", "we test only servers we rent"]);
    rows.push(["Who can read it?", "reads", o.kind === "hosted" ? o.seller : `You and ${o.seller}`, reads(o)]);
    rows.push(["What you look after", "looks", o.kind === "hosted" ? "Very little" : "A server", o.look_after.toLowerCase()]);
    return rows.map(([label, word, big, small]) => make("div", {},
      make("dt", {}, word ? explain(label, words[word]) : label), make("dd", {}, big, make("small", {}, small))));
  }

  function why(o, found) {
    const strength = like(o) ? `, ${like(o)} at ${s.work}` : "";
    if (!o.strong) return `No option${s.country ? ` in ${s.country}` : ""} reaches the strength you ask for. This is the cheapest one with a public score${strength}.`;
    const place = s.country ? `The company and its servers are in ${s.country}. ` : "";
    return `${place}It is the cheapest of the ${found.enough} options that are strong enough${strength}.`;
  }

  function maker(o) {
    if (!o.maker) return "";
    const lab = o.maker.split(", ")[0];
    return ` ${o.model} is an open model made by ${o.maker}: anyone can download it. It runs on the servers of ${o.seller}, so using it sends nothing to ${lab}.`;
  }

  // What a hosted price is made of, rounded like the price itself so that the parts add up to it.
  function split(o) {
    if (!o.parts || o.cost < 1) return "";
    const texts = { new: "for new text", again: "for text it reads again", out: "for the text it writes" };
    const parts = Object.entries(texts).filter(([key]) => o.parts[key]).map(([key, text]) => `${Plan.money(o.parts[key], Math.max(1, Plan.step(o.cost) / 10))} ${text}`);
    return `The price is made of ${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}. `;
  }

  const basis = () => s.basis.replace(/\{(\w+)\}/g, (_, key) => number(v[key]));

  // Whether being busy pays off: the same model, on a rented server and as a service.
  function busy({ own, same, pick }) {
    if (!own || !same) return [];
    const share = own.hours / own.servers / data.hours * 100;
    const use = s.period === "job" ? "You rent the server only until the job is done, and it works day and night until then."
      : `The server would be busy only ${share < 1 ? "less than 1" : number(Math.round(share))}% of the time, and you pay for all of it.`.replace("only less", "less");
    if (own.model === pick.model) return []; // the card says it already
    return [make("p", {}, make("b", {}, "Is renting a server cheaper? "),
      `${own.cost < same.cost ? "Yes, for the same model" : "No"}. The same work with ${own.model} costs about ${Plan.money(own.cost)} on ${own.servers > 1 ? `${own.servers} servers` : "a server"} you rent, and about ${Plan.money(same.cost)} at ${same.seller}. ${use}`)];
  }

  function warning(o) {
    const out = [];
    if (o.strong === false) out.push(`This model is clearly weaker than ${v.need} at ${s.work}. It is ${like(o)}. Expect more mistakes${s.extra ? " and more repairs, which this price leaves out" : ""}.`);
    if (o.strong === null) out.push("Nobody we may quote has scored this model, so we don't know if it is strong enough.");
    if (o.kind === "own" && !o.tested) out.push(`We have not tested this at ${o.seller} yet. The speed comes from the same model and graphics card at another company${o.same_engine ? "" : ", with other server software"}.`);
    return out.join(" ");
  }

  // The same model as our answer has another price, because the server is rented whole.
  function whole(o, pick) {
    if (o.kind !== "own" || pick.kind !== "hosted" || o.model !== pick.model) return "";
    const many = o.servers > 1, share = Math.max(1, Math.round(o.hours / o.servers / data.hours * 100));
    return `Same model as our answer, but on ${many ? "servers" : "a server"} that nobody else uses. As a service, you share servers with others and pay only for your questions. `
      + `Here you pay for ${many ? "whole servers" : "the whole server"}, although your questions keep ${many ? "them" : "it"} busy only about ${share}% of the time. `;
  }

  function option(title, o, pick) {
    const { amount, per } = Plan.price(o, s);
    const note = warning(o) || (like(o) ? `${like(o)[0].toUpperCase()}${like(o).slice(1)} at ${s.work}.` : "");
    const time = o.days ? `One server needs about ${days(o)} days, two need ${days(o, 2)}. ` : "";
    return make("article", { className: "card" }, make("h3", {}, title), make("p", { className: "what" }, Plan.name(o)),
      make("p", { className: "cost-line" }, make("b", {}, amount), ` ${per}`), make("p", {}, `${whole(o, pick)}${time}${reads(o)}. ${note}`));
  }

  function show() {
    const found = Plan.options(data, s, v), { pick, own, cheap, all } = found;
    $("pick").textContent = Plan.name(pick);
    $("why").textContent = why(pick, found) + maker(pick);
    $("warn").textContent = warning(pick);
    $("basis").textContent = split(pick) + basis();
    $("warn").hidden = !warning(pick);
    $("facts").replaceChildren(...facts(pick));

    const others = [];
    const no = `If no AI company may receive ${s.text}`, low = "If a low price matters more than strength";
    if (own && own !== pick) others.push([own === cheap ? `${no}, or a low price matters more than strength` : no, own]);
    if (cheap !== pick && cheap !== own) others.push([low, cheap]);
    $("others").replaceChildren(...others.map(([title, o]) => option(title, o, pick)));
    $("busy").replaceChildren(...busy(found));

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
      make("td", {}, Plan.money(o.cost), s.extra && o.strong === false ? make("small", {}, s.extra) : ""), make("td", {}, like(o) ?? "no score yet"),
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

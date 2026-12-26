// The sums behind each scenario. No page elements here, so that a test can run it without a browser.
const Plan = {
  // The values a page starts with.
  defaults(s) {
    const v = { need: s.need, jobs: s.jobs.map(() => ({})) };
    for (const [key, input] of Object.entries(s.inputs)) v[key] = input.value;
    return v;
  },

  // What one piece of work takes: the figures of the scenario, unless the reader typed others.
  each(s, v, i) {
    return { ...s.jobs[i].tokens, ...v.jobs[i] };
  },

  count(s, v, i) {
    return s.jobs[i].times.reduce((n, key) => n * v[key] / (s.inputs[key].percent ? 100 : 1), 1);
  },

  tokens(s, v) {
    const sum = { new: 0, again: 0, out: 0 };
    s.jobs.forEach((job, i) => {
      const n = Plan.count(s, v, i), each = Plan.each(s, v, i);
      for (const key in sum) sum[key] += n * each[key];
    });
    return sum;
  },

  // A server you rent: how long it works, how many you need, what that costs.
  own(o, s, v, hoursPerMonth) {
    const t = Plan.tokens(s, v), write = s.waits ? o.speed.write_waiting : o.speed.write;
    const hours = (t.new / o.speed.read + t.again / o.speed.again + t.out / write) / 3600;
    if (s.period === "job") return { hours, servers: 1, cost: hours * o.hourly, days: hours / 24 }; // deleted when the work is done
    const busiest = s.peak ? hours / v[s.peak.days] * v[s.peak.share] / 100 : 0; // hours of work that arrive in one hour
    const servers = Math.max(1, Math.ceil(Math.max(hours / hoursPerMonth, busiest)));
    return { hours, servers, cost: servers * o.hourly * hoursPerMonth };
  },

  // A hosted service. Without a price for text read again, it costs as much as new text.
  // Some sellers charge more for long requests. Nobody published how long the requests of these jobs were, so we don't know
  // which price counts: `cost` has the higher one for all work of agents, `least` the lower one.
  hosted(o, s, v) {
    const sum = (long) => {
      const parts = { new: 0, again: 0, out: 0 };
      s.jobs.forEach((job, i) => {
        const n = Plan.count(s, v, i), each = Plan.each(s, v, i);
        const p = each.again && long ? long : o.price;
        const first = each.again ? p.cache_write ?? p.input : p.input;
        parts.new += n * each.new * first / 1e6;
        parts.again += n * each.again * (p.cached ?? p.input) / 1e6;
        parts.out += n * each.out * p.output / 1e6;
      });
      return { cost: parts.new + parts.again + parts.out, parts };
    };
    return { ...sum(o.long), least: sum(null).cost };
  },

  // true, false, or null when nobody has scored the model
  strong(o, s, v, levels) {
    const score = o.strength[s.domain];
    return score ? score.high >= levels[s.domain].find(([name]) => name === v.need)[1] : null;
  },

  // Every option with its cost, cheapest first, and the ones to show at the top.
  options(data, s, v) {
    const all = data.options.map((o) => ({
      ...o,
      ...(o.kind === "own" ? Plan.own(o, s, v, data.hours) : Plan.hosted(o, s, v)),
      strong: Plan.strong(o, s, v, data.levels),
      home: !s.country || o.country === s.country,
    })).sort((a, b) => a.cost - b.cost);
    const servers = all.filter((o) => o.home && o.kind === "own"), power = (o) => o.strength[s.domain]?.score ?? 0;
    // At the same price as shown, the stronger model.
    const own = servers.filter((o) => Plan.money(o.cost) === Plan.money(servers[0].cost)).sort((a, b) => power(b) - power(a))[0];
    const open = all.filter((o) => o.home);
    const pick = open.find((o) => o.strong) ?? open.find((o) => o.kind === "hosted" && o.strong !== null) ?? own;
    const same = own && open.find((o) => o.kind === "hosted" && o.model === own.model);
    // What an AI company runs for you: strong enough, or else the cheapest one that somebody has scored.
    const service = open.find((o) => o.kind === "hosted" && o.strong) ?? open.find((o) => o.kind === "hosted" && o.strong !== null);
    return { all, pick, own, same, service, cheap: open[0], enough: open.filter((o) => o.strong).length };
  },

  // From which number of the reader's first input a rented server costs less than the service. null if never.
  // One more server costs as much as a full one, so we try 1, 2, 3 servers and so on.
  turn(s, v, own, service, hoursPerMonth) {
    const [key, input] = Object.entries(s.inputs)[0], server = own.cost / own.servers;
    for (let servers = 1; servers <= 100; servers++) {
      const n = v[key] * servers * server / service.cost;
      if (n > input.max) return null;
      if (Plan.own(own, s, { ...v, [key]: n }, hoursPerMonth).servers <= servers) return n;
    }
    return null;
  },

  // Stay with a service, or rent? The same rule for every kind of work.
  conclusion(data, s, v) {
    const found = Plan.options(data, s, v), { own, same, service } = found;
    const peer = own && found.all.find((o) => o.home && o.kind === "hosted" && o.model !== own.model && o.model !== service?.model
      && own.strength[s.domain]?.like === `about as strong as ${o.model}`);
    let verdict = "Stay", why;
    const input = Object.values(s.inputs)[0], unit = input.label.toLowerCase();
    if (!own) why = "We have not tested a server for this yet.";
    else if (!service) [verdict, why] = ["Rent", "We know no service that fits."];
    else if (own.cost < service.cost && own.strong) [verdict, why] = ["Rent", "The server costs less, and its model is strong enough."];
    else if (own.cost < service.cost) [verdict, why] = ["Not proven yet", "The rented model is weaker, and nobody has shown that it can finish this work."];
    else {
      const n = s.period === "month" ? Plan.turn(s, v, own, service, data.hours) : null;
      why = n ? `Renting costs less from about ${Plan.round(n)} ${unit}${own.strong ? "" : ", with a weaker model"}.`
        : `More work needs more servers, so renting never costs less. Rent only if no AI company may receive ${s.text}.`;
    }
    // The same model without the server, and another one of the same strength, show what the renting itself saves.
    const alike = [];
    if (same && same !== service) alike.push(`${same.model} at ${same.seller}, ${Plan.money(same.cost)}`);
    if (peer) alike.push(`${peer.model}, ${Plan.price(peer, s).amount.replace(/^(About|At least) /, "")}`);
    return { ...found, verdict, why, alike };
  },

  // ---- words ----

  // Two digits are enough for an estimate.
  step: (n) => 10 ** Math.max(0, Math.floor(Math.log10(n)) - 1),

  round: (n) => (Math.round(n / Plan.step(n)) * Plan.step(n)).toLocaleString("en-US"),

  money(n, digits = Plan.step(n)) {
    if (n < 1) return "less than $1";
    return `$${(Math.round(n / digits) * digits).toLocaleString("en-US")}`;
  },

  // A weaker model needs more repairs, which nobody has counted, so its price is a minimum. A server that is rented for the
  // whole month anyway costs the same.
  minimum: (o, s) => Boolean(s.extra && o.strong === false && !(o.kind === "own" && s.period === "month")),

  // The price, and what it leaves out.
  price(o, s) {
    const least = Plan.minimum(o, s);
    const low = Plan.money(o.least ?? o.cost), high = Plan.money(o.cost);
    const paid = s.period === "month" && (o.kind === "own" ? "paid day and night" : "paid by use");
    return {
      amount: low === high ? `${least ? "At least" : "About"} ${high}` : `${low} to ${high}`,
      per: [s.period === "month" ? "a month" : `for ${s.unit}`, s.covers, paid, least && s.extra].filter(Boolean).join(", ").replace("a month, for", "a month for"),
    };
  },

  name(o) {
    if (o.kind === "hosted") return `Use ${o.model} as a service from ${o.seller}`;
    return `Rent ${o.servers === 1 ? "a whole" : `${o.servers.toLocaleString("en-US")} whole`} ${o.gpu} server${o.servers > 1 ? "s" : ""} at ${o.seller}, and run ${o.model} on ${o.servers > 1 ? "them" : "it"}`;
  },
};
if (typeof module !== "undefined") module.exports = Plan;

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
  hosted(o, s, v) {
    const parts = { new: 0, again: 0, out: 0 };
    s.jobs.forEach((job, i) => {
      const n = Plan.count(s, v, i), each = Plan.each(s, v, i);
      const p = each.again && o.long ? o.long : o.price; // agents send long texts, and some sellers charge more for those
      const first = each.again ? p.cache_write ?? p.input : p.input;
      parts.new += n * each.new * first / 1e6;
      parts.again += n * each.again * (p.cached ?? p.input) / 1e6;
      parts.out += n * each.out * p.output / 1e6;
    });
    return { cost: parts.new + parts.again + parts.out, parts };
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
    const own = all.find((o) => o.home && o.kind === "own");
    const open = all.filter((o) => o.home);
    const pick = open.find((o) => o.strong) ?? open.find((o) => o.kind === "hosted" && o.strong !== null) ?? own;
    const same = own && open.find((o) => o.kind === "hosted" && o.model === own.model);
    return { all, pick, own, same, cheap: open[0], enough: open.filter((o) => o.strong).length };
  },

  // ---- words ----

  // Two digits are enough for an estimate.
  step: (n) => 10 ** Math.max(0, Math.floor(Math.log10(n)) - 1),

  money(n, digits = Plan.step(n)) {
    if (n < 1) return "less than $1";
    return `$${(Math.round(n / digits) * digits).toLocaleString("en-US")}`;
  },

  // The price, and what it leaves out. A weaker model needs more repairs, which nobody has counted, so its price is a minimum.
  price(o, s) {
    const least = s.extra && o.strong === false;
    const paid = s.period === "month" && (o.kind === "own" ? "paid day and night" : "paid by use");
    return {
      amount: `${least ? "At least" : "About"} ${Plan.money(o.cost)}`,
      per: [s.period === "month" ? "a month" : `for ${s.unit}`, s.covers, paid, least && s.extra].filter(Boolean).join(", ").replace("a month, for", "a month for"),
    };
  },

  name(o) {
    if (o.kind === "hosted") return `Use ${o.model} as a service from ${o.seller}`;
    return `Rent ${o.servers === 1 ? "a whole" : `${o.servers.toLocaleString("en-US")} whole`} ${o.gpu} server${o.servers > 1 ? "s" : ""} at ${o.seller}, and run ${o.model} on ${o.servers > 1 ? "them" : "it"}`;
  },
};
if (typeof module !== "undefined") module.exports = Plan;

// The sums behind each scenario. No page elements here, so that a test can run it without a browser.
const Plan = {
  // The values a page starts with.
  defaults(s) {
    const v = { leave: "yes", need: s.need, jobs: s.jobs.map(() => ({})) };
    for (const [key, input] of Object.entries(s.inputs)) v[key] = input.value;
    for (const [key, choice] of Object.entries(s.choices)) v[key] = Object.keys(choice.options)[0];
    return v;
  },

  // What one piece of work takes: the figures of the scenario, unless the reader typed others.
  each(s, v, i) {
    const job = s.jobs[i];
    return { ...(job.by ? job.tokens[v[job.by]] : job.tokens), ...v.jobs[i] };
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

  // Your own server: how long it works, how many you need, what that costs.
  own(o, s, v, hoursPerMonth) {
    const t = Plan.tokens(s, v), write = s.waits ? o.speed.write_waiting : o.speed.write;
    const hours = (t.new / o.speed.read + t.again / o.speed.again + t.out / write) / 3600;
    if (s.period === "job") { // deleted when the work is done
      const servers = Math.max(1, Math.ceil(hours / (v[s.deadline] * hoursPerMonth)));
      return { hours, servers, cost: hours * o.hourly, days: hours / servers / 24 };
    }
    const busiest = s.peak ? hours / v[s.peak.days] * v[s.peak.share] / 100 : 0; // hours of work that arrive in one hour
    const servers = Math.max(1, Math.ceil(Math.max(hours / hoursPerMonth, busiest)));
    return { hours, servers, cost: servers * o.hourly * hoursPerMonth };
  },

  // A hosted service. Without a price for text read again, it costs as much as new text.
  hosted(o, s, v) {
    const cost = s.jobs.reduce((sum, job, i) => {
      const n = Plan.count(s, v, i), each = Plan.each(s, v, i);
      const p = each.again && o.long ? o.long : o.price; // agents send long texts, and some sellers charge more for those
      const first = each.again ? p.cache_write ?? p.input : p.input;
      return sum + n * (each.new * first + each.again * (p.cached ?? p.input) + each.out * p.output) / 1e6;
    }, 0);
    return { cost };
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
    const service = open.find((o) => o.strong) ?? open.find((o) => o.kind === "hosted" && o.strong !== null);
    const pick = v.leave === "yes" ? service ?? own : own;
    const cheap = v.leave === "yes" ? open.find((o) => o.kind === "hosted" && o.strong !== null) : undefined;
    const same = own && open.find((o) => o.kind === "hosted" && o.model === own.model);
    return { all, pick, own, same, service, cheap: cheap === pick ? undefined : cheap, enough: open.filter((o) => o.strong).length };
  },

  // ---- words ----

  money(n) {
    if (n < 1) return "less than $1";
    const digits = 10 ** Math.max(0, Math.floor(Math.log10(n)) - 1);
    return `$${(Math.round(n / digits) * digits).toLocaleString("en-US")}`;
  },

  name(o) {
    if (o.kind === "hosted") return `Use ${o.model}, run by ${o.seller}`;
    return `Rent ${o.servers === 1 ? "one" : o.servers.toLocaleString("en-US")} ${o.gpu} server${o.servers > 1 ? "s" : ""} at ${o.seller}, and run ${o.model} on ${o.servers > 1 ? "them" : "it"}`;
  },
};
if (typeof module !== "undefined") module.exports = Plan;

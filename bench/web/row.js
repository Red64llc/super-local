// One conclusion in one row: the kind of work, stay or rent, both prices, and what would change the answer.
// The first page shows one for each scenario, and each scenario's page starts with its own.
function conclusionRow(data, s, v, link) {
  const make = (tag, className, ...children) => {
    const node = Object.assign(document.createElement(tag), { className });
    node.append(...children);
    return node;
  };
  const { own, service, verdict, why, alike } = Plan.conclusion(data, s, v);
  const title = s.row.replace(/\{(\w+)\}/g, (_, key) => v[key].toLocaleString("en-US"));
  const per = s.period === "month" ? " a month" : " for the job";

  function offer(label, o) {
    if (!o) return make("div", "offer", make("h3", "", label), make("p", "", "Not known yet"));
    const least = Plan.minimum(o, s), { amount } = Plan.price(o, s);
    const strength = o.strength[s.domain]?.like;
    const note = o.kind === "own" && service && o.model === service.model ? "the same model" : strength;
    return make("div", "offer", make("h3", "", label),
      make("p", "", make("b", "", amount.replace(/^About /, "").replace(/^At least/, "from")), per),
      make("p", "", o.kind === "own" ? `${o.model}${o.servers > 1 ? `, ${o.servers} servers` : ""}` : `${o.model}, from ${o.seller}`,
        make("small", "", [note, least && s.extra].filter(Boolean).join(", "))));
  }

  const row = make(link ? "a" : "article", "row",
    make("div", "work", make("h2", "", title), make("p", `verdict ${verdict === "Not proven yet" ? "open-question" : ""}`, verdict)),
    offer("As a service", service), offer("Open model on a GPU you rent", own),
    make("div", "change", make("p", "", why),
      ...(alike.length ? [make("p", "", `As strong as the rented model, as a service: ${alike.join(", or ")}.`)] : []),
      ...(link ? [make("b", "more", "See why, and use your numbers")] : [])));
  if (link) row.href = link;
  return row;
}

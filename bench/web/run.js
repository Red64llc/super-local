{
  const data = JSON.parse(document.getElementById("data").textContent);
  const $ = (id) => document.getElementById(id);
  const make = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  // The same as explain() in publish.py: a label with an "i" beside it.
  const explain = (label, word) => {
    const button = make("button", { type: "button", className: "info", ariaLabel: `What this means: ${label}` }, "i");
    const term = make("span", { className: "term" }, label.slice(0, label.lastIndexOf(" ") + 1),
      make("span", { className: "keep" }, label.slice(label.lastIndexOf(" ") + 1), button));
    term.dataset.info = data.words[word];
    return term;
  };
  const people = (n) => (n === 1 ? "1 person" : `${n} people`);
  const ms = (s) => `${(s * 1000).toFixed(0)} ms`;
  const levels = data.levels.filter((l) => l.start !== null && l.token !== null);
  let level = levels.find((l) => l.users === data.best) || levels[0];

  // ---- the crowd ----

  function person(i, happy) {
    const shirt = happy ? data.shirts[i % data.shirts.length] : "#5E7F88";
    const skin = data.skin[(i * 3) % data.skin.length];
    const box = (x, y, w, h, fill) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${fill}"/>`;
    const cloud = happy ? "" : box(2, -4, 1, 2, "#FF6B6B") + box(2, -1, 1, 1, "#FF6B6B");
    return `<svg viewBox="0 -4 5 11" class="${happy ? "" : "waiting-too-long"}" style="--n:${i}" shape-rendering="crispEdges">` +
      cloud + box(1, 0, 3, 2, skin) + box(0, 2, 5, 3, shirt) + box(0, 4, 1, 1, skin) + box(4, 4, 1, 1, skin) +
      box(1, 5, 1, 2, "#C9D6DF") + box(3, 5, 1, 2, "#C9D6DF") + "</svg>";
  }

  function show() {
    const n = level.users;
    // Rounded down, so that a crowd is never shown happier than it was.
    const happy = Math.floor(n * level.within + 1e-9);
    const passed = level.within >= data.share;
    $("crowd").style.setProperty("--size", `${n <= 4 ? 54 : n <= 8 ? 44 : n <= 16 ? 34 : n <= 32 ? 25 : 18}px`);
    $("crowd").innerHTML = Array.from({ length: n }, (_, i) => person(i, passed || i < happy)).join("");
    document.body.classList.toggle("upset", !passed);
    const share = Math.round(level.within * 100);
    $("mood").replaceChildren(
      make("b", { className: passed ? "good" : "bad" }, passed ? "✓ Served well. " : "✗ Too slow. "),
      `${share}% of requests were `, explain("within our limits", "limits"),
      `. The first word comes after ${level.start.toFixed(1)} s, and a whole reply takes ${level.finish.toFixed(0)} s. ` +
      `That is ${Math.round(level.hour).toLocaleString("en-US")} `, explain("replies an hour", "hour"), ".");
    $("who").textContent = n === 1 ? "one user" : `each of ${n} users at once`;
    stop();
  }

  // ---- the replay ----

  const text = "I am an open model. Anyone can download me and run me on a server they choose, so your questions don't have to go to " +
    "the company that made me. This text was written in advance to show my speed. What you should judge here is the wait before " +
    "the first word, and whether you can read along without losing patience. Now pick a bigger crowd and watch what happens.";
  const tokens = text.match(/.{1,4}/gs);
  let frame = 0;

  function stop() {
    cancelAnimationFrame(frame);
    $("play").textContent = "Play it";
  }

  function play() {
    stop();
    const { start, token, finish, users } = level;
    const began = performance.now();
    $("play").textContent = "Start again";
    $("after").textContent = "";
    const tick = () => {
      const s = (performance.now() - began) / 1000;
      const count = Math.max(0, Math.min(tokens.length, Math.floor((s - start) / token) + 1));
      $("typed").textContent = count ? tokens.slice(0, count).join("") : "…";
      $("clock").textContent = `${Math.min(s, start + (tokens.length - 1) * token).toFixed(1)} s`;
      if (count < tokens.length) frame = requestAnimationFrame(tick);
      else {
        $("after").textContent = `for about ${tokens.length} tokens. The full reply in the test took ${finish.toFixed(0)} s with ${people(users)}.`;
        stop();
      }
    };
    tick();
  }

  // ---- the chart ----

  function pace() {
    const top = Math.max(data.limit, ...levels.map((l) => l.token95 ?? l.token)) * 1.02;
    const wide = (s) => `${(s / top) * 100}%`;
    const rows = levels.map((l) => {
      const row = make("div", { className: l.within >= data.share ? "" : "miss" });
      const bar = make("span", { className: "bar", title: `${people(l.users)}: median ${ms(l.token)}, 95% under ${ms(l.token95)}` });
      const fill = make("i"), mark = make("b");
      fill.style.width = wide(l.token);
      mark.style.left = wide(l.token95);
      bar.append(fill, mark);
      row.append(make("span", {}, people(l.users)), bar, make("span", {}, ms(l.token) + (l.within >= data.share ? "" : " ✗")));
      return row;
    });
    const line = make("hr");
    line.style.left = `calc(var(--name) + (100% - var(--name) - var(--value)) * ${data.limit / top})`;
    $("pace").replaceChildren(...rows, line);
  }

  // ---- the cost ----

  function cost() {
    const raw = 10 ** (3 + $("volume").value / 30); // from 1,000 to 10 million
    const step = 10 ** (Math.floor(Math.log10(raw)) - 1);
    const volume = Math.round(raw / step) * step;
    $("replies").textContent = volume.toLocaleString("en-US");
    $("volume").setAttribute("aria-valuetext", `${volume.toLocaleString("en-US")} replies a month`);
    const servers = Math.ceil(volume / data.capacity);
    const rows = [
      { name: "Your own rented server", note: servers === 1 ? "1 server" : `${servers} servers`, usd: servers * data.monthly, own: true },
      ...data.hosted.map((h) => ({
        name: h.name, usd: h.reply * volume,
        note: h.from === "never" ? "always cheaper than your own" : `your own is cheaper ${h.from} replies`,
      })),
    ];
    const most = Math.max(...rows.map((r) => r.usd)), least = Math.min(...rows.map((r) => r.usd));
    $("cost").replaceChildren(...rows.map((r) => {
      const bar = make("i");
      bar.style.width = `${(r.usd / most) * 100}%`;
      const usd = r.usd.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: r.usd < 10 ? 2 : 0 });
      const names = [r.own ? "own" : "", r.usd === least ? "least" : ""].join(" ");
      return make("div", { className: names }, make("span", {}, r.own ? explain(r.name, "own") : r.name, make("small", {}, r.note)), bar, make("b", {}, usd));
    }));
  }

  // ---- start ----

  if (levels.length) {
    for (const l of levels) {
      const input = make("input", { type: "radio", name: "level", checked: l === level, ariaLabel: people(l.users) });
      input.addEventListener("change", () => { level = l; show(); });
      $("levels").append(make("label", {}, input, make("span", {}, String(l.users))));
    }
    $("play").addEventListener("click", play);
    show();
    pace();
  } else {
    $("levels").remove();
    document.querySelector(".feel").remove();
    $("pace").textContent = "Not measured in this run.";
  }
  if (data.capacity) {
    $("volume").addEventListener("input", cost);
    cost();
  } else {
    $("volume").remove();
    document.querySelector(".volume").remove();
    $("cost").textContent = "Not calculated, because no crowd was served within the limits.";
  }
}

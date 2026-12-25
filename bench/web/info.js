// The same as explain() in publish.py: a label with an "i" beside it.
function explain(label, meaning) {
  const cut = label.lastIndexOf(" ") + 1; // the last word stays on one line with its icon
  const button = Object.assign(document.createElement("button"), { type: "button", className: "info", textContent: "i" });
  button.ariaLabel = `What this means: ${label}`;
  const keep = Object.assign(document.createElement("span"), { className: "keep" });
  keep.append(label.slice(cut), button);
  const term = Object.assign(document.createElement("span"), { className: "term" });
  term.append(label.slice(0, cut), keep);
  term.dataset.info = meaning;
  return term;
}

// Shows what a label means: when the mouse is over it, when its "i" has the keyboard focus, or after a tap on it.
{
  const tip = document.createElement("div");
  tip.id = "tip";
  tip.role = "tooltip";
  tip.hidden = true;
  document.body.append(tip);
  let shown = null, timer = 0;

  function show(term) {
    clearTimeout(timer);
    if (term === shown) return;
    hide();
    const icon = term.querySelector(".info");
    shown = term;
    tip.textContent = term.dataset.info;
    tip.hidden = false;
    icon.setAttribute("aria-describedby", "tip");
    const at = icon.getBoundingClientRect(), box = tip.getBoundingClientRect();
    const wide = document.documentElement.clientWidth;
    const left = Math.min(Math.max(12, at.left + at.width / 2 - box.width / 2), wide - box.width - 12);
    const above = at.bottom + 10 + box.height > innerHeight && at.top - 10 - box.height > 0;
    tip.style.left = `${left}px`;
    tip.style.top = `${above ? at.top - 10 - box.height : at.bottom + 10}px`;
  }

  function hide() {
    clearTimeout(timer);
    shown?.querySelector(".info")?.removeAttribute("aria-describedby");
    shown = null;
    tip.hidden = true;
  }

  const term = (event) => event.target.closest?.("[data-info]");
  document.addEventListener("pointerover", (event) => {
    if (event.pointerType !== "mouse") return;
    if (term(event)) show(term(event));
    else if (event.target === tip) clearTimeout(timer); // the text can be reached and selected
    else if (shown) {
      clearTimeout(timer);
      timer = setTimeout(hide, 200);
    }
  });
  document.addEventListener("focusin", (event) => {
    if (event.target.closest(".info")) show(term(event));
    else hide();
  });
  document.addEventListener("click", (event) => {
    if (term(event)) show(term(event));
    else if (event.target !== tip) hide();
  });
  document.addEventListener("keydown", (event) => event.key === "Escape" && hide());
  addEventListener("scroll", hide, { passive: true });
  addEventListener("resize", hide);
}

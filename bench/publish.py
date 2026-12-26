"""The public pages: a first page with scenarios, one page for each scenario, one that compares every setup, one with
the open models worth a test, and one for each saved result.

`build` only writes files on this computer. `publish` sends saved results to GitHub, after asking, and a workflow there
(.github/workflows/pages.yml) builds the same pages from them. Every number comes from a result file or from config/, with
the same calculations as the report. The people, bubbles and faces are decoration, except where the page counts them.
"""

import html
import json
import math
import re
import shutil
import sys
from string import Template

from rich.prompt import Confirm

from . import costs, go, guard, load, open_models, report, scenarios, strength
from .game import COLORS, SHIRTS, SKIN
from .paths import ROOT

WEB = ROOT / "bench" / "web"
SITE = ROOT / "site"  # built, never committed
REPOSITORY = "https://github.com/red64llc/super-local"
ENGINES = {"vllm": "vLLM", "llama.cpp": "llama.cpp", "ollama": "Ollama"}
# What must never reach a public page. The tool does not write any of it into a result, so this is a second look.
PRIVATE = {
    "an IP address": r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])",
    "an email address": r"[\w.+-]+@[\w-]+\.\w+",
    "a folder of a person": r"/(?:Users|home)/\w+",
    "a key": r"PRIVATE KEY|\brpa_\w{8}|\bSCW[A-Z0-9]{17}\b|\bhf_\w{8}|\bsk-\w{8}|\bssh-(?:rsa|ed25519) ",
}
SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9._-]*", re.IGNORECASE)


def e(value):
    return html.escape(str(value))


def words():
    """What a label means, for the "i" beside it. The key is the label itself, or a short name used in a template."""
    return json.loads((WEB / "words.json").read_text(encoding="utf-8"))


def explain(label, word=None, inside=""):
    """A label with an "i" that explains it, or the plain label if it needs none. `inside` is for text that is HTML already."""
    known = words()
    shown = inside or e(label)
    if word is None and label not in known:
        return shown
    # The last word stays on one line with its icon.
    start, space, last = shown.rpartition(" ") if "<" not in shown else ("", "", shown)
    button = f'<button type="button" class="info" aria-label="What this means: {e(label)}">i</button>'
    return f'<span class="term" data-info="{e(known[word or label])}">{start}{space}<span class="keep">{last}{button}</span></span>'


def read(path):
    """A saved result, refused if it holds something private."""
    text = path.read_text()
    for what, pattern in PRIVATE.items():
        if re.search(pattern, text):
            raise guard.Refused(f"{path.name} seems to hold {what}. Nothing was built from it or published.")
    if not SAFE_NAME.fullmatch(path.stem):
        raise guard.Refused(f"{path.name}: use only letters, digits, dots and dashes in the name of a result.")
    return json.loads(text)


# ---- what a page says ----


def gpu(c):
    return f"{c.machine['provider'].capitalize()} {c.machine['gpu']}"


def name(c):
    return f"{c.model['name']} in {precision(c)} on a rented {c.machine['gpu']}"


def precision(c):
    return c.model["precision"].partition(" (")[0]


def first_miss(c):
    """The first number of users that did not pass, if the test got that far."""
    return next((s for s in c.steps if s["within_limits"] < load.SHARE), None)


def headline(c):
    if not c.steps:
        return f"{name(c)}: the crowd never came"
    if not c.best:
        return f"{name(c)} is too slow, even for one"
    n = c.best["users"]
    return f"{name(c)} keeps {n} chat{'s' if n > 1 else ''} going at once"


def story(c):
    if not c.steps:
        return "This run stopped before the load test, so there is no result for several users."
    miss = first_miss(c)
    if not miss:
        return f"We stopped at {c.steps[-1]['users']} and it was still within our limits. It may handle more."
    slow = []
    if (miss["first_token_s_p95"] or 0) > load.FIRST_TOKEN_S:
        slow.append("people wait too long for the first word")
    if (miss["per_token_s_p95"] or 0) > load.PER_TOKEN_S:
        slow.append("the words come out too slowly")
    if miss["failed"]:
        slow.append(f"{miss['failed']} of {miss['requests']} requests failed")
    why = " and ".join(slow) or "too many replies are over our limits"
    return f"At {miss['users']}, {why}."


def renting(c, published):
    """From how many replies a month this server costs less than a service. Another open model's price says nothing here."""
    rows = [
        [
            f"The same model at {p['seller']}" if "same_as" in p else p["model"],
            f"${report.hosted_reply(p) * 1000:,.2f}",
            c.break_even(p).partition(" to ")[0],
        ]
        for p in published["prices"]
        if p.get("same_as", c.model["name"]) == c.model["name"]
    ]
    return table(
        ["Service", "1,000 replies", "Renting costs less"], sorted(rows, key=lambda r: float(r[1][1:]), reverse=True)
    )


def data(c):
    """The numbers the page's script needs."""
    return {
        "levels": [
            {
                "users": s["users"],
                "start": s["first_answer_s_p50"],
                "token": s["per_token_s_p50"],
                "token95": s["per_token_s_p95"],
                "finish": s["latency_s_p50"],
                "within": s["within_limits"],
                "hour": s["requests_per_s"] * 3600,
            }
            for s in c.steps
        ],
        "best": c.best["users"] if c.best else None,
        "share": load.SHARE,
        "limit": load.PER_TOKEN_S,
        "words": {word: words()[word] for word in ("limits", "hour")},
        "skin": SKIN,
        "shirts": SHIRTS,
    }


def stack(c):
    """The layers of this configuration, from the bottom up: key, name, what it is, whether we set it up."""
    ours = c.machine["provider"] == "scaleway"
    layers = [
        ("server", "GPU server", gpu(c), True),
        ("linux", "Linux", "Our hardened Debian" if ours else "The provider's own, not ours", ours),
        (
            "engine",
            "Engine",
            f"{ENGINES.get(c.config['engine'], c.config['engine'])} {c.result['engine_version']}",
            True,
        ),
        ("model", "Model", f"{c.model['name']}, {c.model['precision'].split(' (')[0]}", True),
    ]
    if "with-router" in c.result["workloads"]:
        layers.append(("router", "Router", "LiteLLM, tested with and without", True))
    return layers


def shade(color, share):
    return "#" + "".join(f"{round(int(color[i : i + 2], 16) * share):02X}" for i in (1, 3, 5))


def picture(layers):
    """The stack as drawn in docs/images/layers.svg, with a face on top that shows how the crowd feels."""
    step, half, thick, middle = 58, 110, 14, 120
    height = 2 * 55 + thick + step * (len(layers) - 1) + 16
    out = [
        f'<svg class="stack" viewBox="0 0 470 {height}" role="img" aria-label="The layers of this setup, from the bottom up: '
        f'{e("; ".join(f"{title}: {text}" for _, title, text, _ in layers))}">'
    ]
    for i, (key, title, text, ours) in enumerate(layers):
        x, y, color = middle, height - 8 - 55 - thick - step * i, COLORS[key]
        top = f"M{x} {y - 55}L{x + half} {y}L{x} {y + 55}L{x - half} {y}Z"
        left = f"M{x - half} {y}L{x} {y + 55}V{y + 55 + thick}L{x - half} {y + thick}Z"
        right = f"M{x + half} {y}L{x} {y + 55}V{y + 55 + thick}L{x + half} {y + thick}Z"
        if ours:
            sides = f'<path d="{left}" fill="{shade(color, 0.75)}"/><path d="{right}" fill="{shade(color, 0.55)}"/>'
            shape = f'{sides}<path d="{top}" fill="{color}"/>'
        else:
            shape = f'<path d="{left}{right}{top}" fill="#0B2027" stroke="{color}" stroke-dasharray="4 5" stroke-opacity=".7"/>'
        out.append(f'<g class="layer" style="--i:{i}" data-info="{e(words()[title])}">{shape}')
        if i == len(layers) - 1:  # drawn flat, then laid down on the layer
            out.append(
                f'<g id="face" transform="matrix(1 .5 -1 .5 {x} {y})" fill="none" stroke="#0B2027" stroke-width="6" '
                'stroke-linecap="round"><g transform="rotate(-45)"><path class="eyes" d="M-24 -14v8M24 -14v8"/>'
                '<path class="happy" d="M-22 14q22 24 44 0"/><path class="sad" d="M-20 28q20 -22 40 0"/></g></g>'
            )
        edge = x + half  # the next layer covers all but the front, so the label sits level with the right corner
        out.append(
            f'<path d="M{edge + 6} {y}h20" stroke="{color}" stroke-width="1.5"/>'
            f'<circle cx="{edge + 28}" cy="{y}" r="3" fill="{color}"/>'
            f'<text x="{edge + 40}" y="{y - 3}" class="t">{e(title)}</text>'
            f'<text x="{edge + 40}" y="{y + 15}" class="s">{e(text)}</text>'
            f'<g class="info" tabindex="0" role="button" aria-label="What this means: {e(title)}" '
            f'transform="translate({edge + 60 + 9 * len(title)} {y - 8})"><circle r="8"/><text y="4">i</text></g></g>'
        )
    return "".join([*out, "</svg>"])


def stopwatch(c):
    """One user, four kinds of question: the wait, then the writing."""
    tests = [
        ("chat", "A short question"),
        ("document", "A new long document, about 7,500 words"),
        ("document-again", "The next question about that document"),
        ("coding", "A coding chat that keeps growing"),
    ]
    found = [(label, c.speed(w, "first_answer_s_p50"), c.speed(w, "latency_s_p50"), w) for w, label in tests]
    found = [f for f in found if f[1] is not None and f[2] is not None]
    if not found:
        return "<p>Not measured in this run.</p>"
    longest, out = max(f[2] for f in found), []
    for label, start, finish, workload in found:
        over = (c.speed(workload, "first_token_s_p95") or 0) > load.FIRST_TOKEN_S
        note = f' <b class="bad">✗ over our {load.FIRST_TOKEN_S:g} s limit</b>' if over else ""
        words = round(c.speed(workload, "output_tokens"))
        out.append(
            f'<div class="race"><p>{e(label)}</p><div class="track" title="{words} tokens written">'
            f'<i class="wait" style="width:{start / longest * 100:.2f}%"></i>'
            f'<i class="write" style="width:{(finish - start) / longest * 100:.2f}%"></i></div>'
            f"<p>Starts after <b>{start:.1f} s</b>{note}, done after <b>{finish:.1f} s</b> ({words} tokens)</p></div>"
        )
    return "".join(out)


def agents(c):
    """A section of its own, only if the run tested them."""
    levels = c.result["workloads"].get("agents")
    if not levels:
        return ""
    job = guard.load("workloads")["agents"]
    rows = [
        [
            s["users"],
            report.steps_an_hour(s),
            report.seconds(s["latency_s_p50"]),
            f"{s['failed']} of {s['requests']}",
            report.number(s["peak_input_tokens"]),
        ]
        for s in levels
    ]
    return (
        f"<section><h2>{explain('How many agents can work at once?', 'agents')}</h2>"
        f"<p>{e(report.agents_story(c.result, c.config))}</p>"
        + table(
            ["Agents at once", "Steps an hour, all", "One step, median", "Failed steps", "Longest text, tokens"], rows
        )
        + f'<p class="note">Each agent does one job of {job["steps"]} steps, and sends everything so far again at each step. '
        "Our limits for people who wait don't apply here. Real jobs are often longer, and pause while a program runs.</p></section>"
    )


def facts(c):
    """The judged rows of the report, as short lists."""

    def items(rows):
        out = []
        for label, value in rows:
            good = str(value).startswith("yes")
            sign = f'<i class="{"good" if good else "bad"}">{"✓" if good else "✗"}</i>'
            detail = str(value).partition(", ")[2] or (str(value)[3:].strip(" ()") if good else "")
            out.append(f"<li>{sign}<span>{explain(label)}{f'<small>{e(detail)}</small>' if detail else ''}</span></li>")
        return f"<ul>{''.join(out)}</ul>"

    def home(region):
        return report.yes(c.provider["region"] == region == c.servers_in())

    second = f"yes, {', '.join(sorted(c.other_providers))}" if c.other_providers else "no, not yet"
    return (
        f"<div><h3>Who can read your data?</h3><p>{e(c.provider['who_reads'][3:])}.</p>"
        f"{items(c.provider['security'].items())}</div>"
        f"<div><h3>{explain('Is it in your own region?', 'sovereign')}</h3>"
        + items([("For a US company: servers and provider in the US", home("the US"))])
        + items([("For a European company: servers and provider in Europe", home("Europe"))])
        + f"<p>Servers: {e(c.result['location'] or 'unknown')}. Provider: {e(c.provider['company'])}. "
        f"Model made by {e(c.model['maker'])}.</p></div>"
        "<div><h3>Can you leave?</h3>"
        + items(
            [
                ("The model can be downloaded and run elsewhere", "yes"),
                ("Its license allows commercial use", f"yes, {c.model['license']}"),
                ("Your applications connect in a widely used format", "yes, OpenAI's chat format"),
                ("Leave within a month without a penalty", c.provider["leave"]),
                ("Same model and engine tested at a second provider", second),
            ]
        )
        + "</div>"
    )


def table(header, rows):
    same = {"Test": None, "Users at once": "crowd", "Within limits": "limits", "Whole reply, median s": "median"}
    same |= {"First token, median s": "first", "First token, 95% s": "p95"}
    same |= {"1,000 replies": "reply", "Renting costs less": "even"}
    same |= {"Per token, median ms": "token", "Per token, 95% ms": "p95"}
    head = "".join(f"<th>{explain(h, same.get(h))}</th>" for h in header)
    body = "".join("<tr>" + "".join(f"<td>{e(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def all_numbers(c):
    n = report.number
    rows = [
        [
            workload,
            s["users"],
            f"{s['failed']} of {s['requests']}",
            "-" if workload == "agents" else f"{s['within_limits']:.0%} of {s['judged']}",
            n(s["first_token_s_p50"], 2),
            n(s["first_token_s_p95"], 2),
            n(s["per_token_s_p50"] and s["per_token_s_p50"] * 1000, 1),
            n(s["per_token_s_p95"] and s["per_token_s_p95"] * 1000, 1),
            n(s["latency_s_p50"], 1),
            n(s["input_tokens"]),
            n(s["output_tokens"]),
        ]
        for workload, levels in c.result["workloads"].items()
        for s in levels
    ]
    head = ["Test", "Users at once", "Failed", "Within limits", "First token, median s", "First token, 95% s"]
    head += ["Per token, median ms", "Per token, 95% ms", "Whole reply, median s", "Tokens in", "Tokens out"]
    return table(head, rows)


def sources(c, published):
    links = [
        (p["model"], p["source"], p["read_on"])
        for p in published["prices"]
        if p.get("same_as", c.model["name"]) == c.model["name"]
    ]
    links.append(
        (
            f"{gpu(c)}, {c.machine['price_per_hour']} {c.machine['currency']} an hour",
            c.machine["price_source"],
            c.machine["price_date"],
        )
    )
    return "".join(f'<li><a href="{e(url)}">{e(label)}</a>, read {e(day)}</li>' for label, url, day in links)


def quality(c, published):
    scores = published["scores"]
    score = scores["by_model"].get(c.model["name"])
    if not score:
        return "Its maker published no score on the test we quote."
    return (
        f'Its maker reports <a href="{e(score["source"])}">{score["score"]}</a> on {explain(scores["test"])} '
        f"(read {score['read_on']}), with reasoning on, which we switch off or keep low."
    )


def strengths(c):
    """The public scores of this model, for its own page."""
    data, shown = guard.load("strength"), []
    for key, s in strength.of(data, c.model["name"]).items():
        shown.append([data["domains"][key]["name"], f"{s['text']}, {s['note']}" if s["note"] else s["text"], s["raw"]])
    if all(not raw for _, _, raw in shown):
        return "<p>Neither of the two sources we may quote has a score for this model yet.</p>"
    return (
        table(["Strength in", "Result", "Public score, with its margin of error"], shown)
        + f'<p class="note">Scores: {credits(data, dated=True)}. The votes out of 100 are our estimate from those scores.</p>'
    )


# ---- the pages ----


def fill(template, **values):
    text = (WEB / template).read_text(encoding="utf-8")
    text = re.sub(r"\[\[(.+?)\|(\w+)\]\]", lambda m: explain(m[1], m[2]), text)  # [[label|word]] in a template
    return Template(text).substitute(values, repository=REPOSITORY)


def meta(title, text, folder, url):
    """What LinkedIn and others show for a shared link. The workflow takes the picture, so it needs the final address."""
    out = f'<title>{e(title)}</title><meta name="description" content="{e(text)}"><meta property="og:title" content="{e(title)}">'
    out += f'<meta property="og:description" content="{e(text)}"><meta property="og:type" content="article">'
    if url:
        page = f"{url.rstrip('/')}/{folder}"
        out += f'<meta property="og:url" content="{e(page)}"><meta property="og:image" content="{e(page)}card.png">'
        out += '<meta name="twitter:card" content="summary_large_image">'
    return out


def run_page(c, slug, published, url):
    title, text = headline(c), story(c)
    trip = c.result["round_trip_ms"]
    return fill(
        "run.html",
        meta=meta(title, text, f"{slug}/", url),
        title=e(title),
        story=e(text),
        day=e(c.result["date"]),
        picture=picture(stack(c)),
        data=inline(data(c)),
        limit_s=f"{load.FIRST_TOKEN_S:g}",
        share=f"{load.SHARE:.0%}",
        limit_ms=f"{load.PER_TOKEN_S * 1000:.0f}",
        stopwatch=stopwatch(c),
        agents=agents(c),
        monthly=f"${c.monthly:,.0f}",
        renting=renting(c, published),
        capacity=f"It can finish about {c.replies_per_month / 1e6:.1f} million replies a month, if it is always busy."
        if c.replies_per_month
        else "",
        standard=f"{report.STANDARD_INPUT:,} tokens in and {report.STANDARD_OUTPUT} out",
        facts=facts(c),
        complexity=c.provider["complexity"],
        recovery=f"{(c.result['machine_ready_s'] + c.result['model_start_s']) / 60:.0f}",
        network=f"up to {trip / 1000:.2f} s" if trip else "an unmeasured amount",
        quality=quality(c, published),
        strengths=strengths(c),
        cost="an unknown amount" if c.result["run_cost_usd"] is None else f"about ${c.result['run_cost_usd']:.2f}",
        file=e(slug),
        name=e(c.name),
        purpose=e(c.config["purpose"]),
        numbers=all_numbers(c),
        machine=table(["The machine", ""], [[k, c.fact(k)] for k in c.result["facts"]]),
        sources=sources(c, published),
    )


def card(c, slug):
    best = c.best
    figures = [
        ("Chats at once", "crowd", c.load().partition(":")[0]),
        ("First word, one user", "first", report.seconds(c.speed("chat", "first_answer_s_p50"))),
        ("A month, nonstop", "month", f"${c.monthly:,.0f}"),
    ]
    people = "<i></i>" * (best["users"] if best else 0)
    return (
        f'<article class="card" data-setup="{e(slug)}"><h2><a href="../{e(slug)}/index.html">{e(name(c))}</a></h2>'
        f"<p>{e(ENGINES.get(c.config['engine'], c.config['engine']))}, {e(precision(c))}, "
        f"{e(c.provider['company'])}</p><div class='people' aria-hidden='true'>{people}</div>"
        f"<dl>{''.join(f'<div><dt>{explain(k, word)}</dt><dd>{e(v)}</dd></div>' for k, word, v in figures)}</dl>"
        f'<p>{e(story(c))}</p><a class="open" href="../{e(slug)}/index.html">Open the report</a></article>'
    )


def strength_cells(shown):
    """Strength and cost for strength in one domain. The page's script swaps them when the reader picks another domain."""
    cells = []
    for value, text, note in ((shown["score"], shown["text"], shown["note"]), (shown["worth"], shown["price"], "")):
        cells.append(
            f'<td data-value="{"" if value is None else value}"><span>{e(text)}</span><small>{e(note)}</small></td>'
        )
    return "".join(cells)


def credits(data, dated=False, domains=None):
    """The credit that both licenses ask for, with the days of the scores. `domains` leaves out what a page doesn't show."""
    out = []
    for key, source in data["sources"].items():
        days = {
            s["date"]
            for d, scores in data["scores"].items()
            if data["domains"][d]["source"] == key and (domains is None or d in domains)
            for s in scores.values()
        }
        if not days:
            continue
        when = f", scores of {e(', '.join(sorted(days)))}" if dated else ""
        out.append(
            f'<a href="{e(source["url"])}">{e(source["name"])}</a> '
            f'(<a href="{e(source["license_url"])}">{e(source["license"])}</a>{when})'
        )
    return " and ".join(out)


def side_by_side(columns):
    """One row per setup. The page's script (compare.js) filters and sorts the rows, and ticks the best of those shown."""
    data = guard.load("strength")
    first = next(iter(data["domains"]))
    strengths = {slug: strength.of(data, c.model["name"], c.bill(data["replies"])) for c, slug in columns}

    def speed(workload, field):
        return lambda c: c.speed(workload, field)

    numbers = [  # key, label, the word that explains it, value, how to show it, which one is best. Add a measure here
        (
            "chats",
            "Chats at once",
            "crowd",
            lambda c: c.best["users"] if c.best else 0 if c.steps else None,
            None,
            "max",
        ),
        ("short", "First word, short question", "first", speed("chat", "first_answer_s_p50"), report.seconds, "min"),
        (
            "document",
            "First word, new long document",
            "first",
            speed("document", "first_answer_s_p50"),
            report.seconds,
            "min",
        ),
        ("reply", "Whole reply, short question", "median", speed("chat", "latency_s_p50"), report.seconds, "min"),
        ("month", "A month, nonstop", "month", lambda c: c.monthly, "${:,.0f}".format, "min"),
    ]
    if any("agents" in c.result["workloads"] for c, _ in columns):

        def most(c):
            if "agents" in c.result["workloads"]:
                return (report.most_agents(c.result) or {"users": 0})["users"]
            return None

        numbers.insert(1, ("agents", "Agents at once, no failure", "agents", most, str, "max"))
    # Not every model has a score, and that must not hide which of the others is best. Strength itself gets no tick, because
    # models that are close are equal within the margin of error.
    scored = [("strength", "Strength", "max"), ("worth", "Cost for strength", "min")]
    head = "".join(
        f'<th data-key="{key}" data-best="{best}" data-label="{e(label)}">{explain(label, word)}</th>'
        for key, label, word, _, _, best in numbers
    ) + "".join(
        f'<th data-key="{key}" data-best="{best}" data-label="{label}" data-gaps="yes">{explain(label, key)}</th>'
        for key, label, best in scored
    )
    body = []
    for c, slug in columns:
        cells, engine = [], ENGINES.get(c.config["engine"], c.config["engine"])
        for key, _, _, value, show, _ in numbers:
            v = value(c)
            text = c.load().partition(":")[0] if key == "chats" else report.UNKNOWN if v is None else show(v)
            cells.append(f'<td data-value="{"" if v is None else v}"><span>{e(text)}</span></td>')
        body.append(
            f'<tr data-setup="{e(slug)}"><th class="name"><a href="../{e(slug)}/index.html">{e(c.model["name"])}, '
            f"{e(precision(c))}</a>"
            f"<small>{e(engine)} on {e(gpu(c))}, {e(c.result['location'] or 'place unknown')}"
            f"</small></th>{''.join(cells)}{strength_cells(strengths[slug][first])}</tr>"
        )
    # What the filters can narrow by. Cost and chats are filtered on the numbers in the table.
    setups = {
        slug: {
            "region": c.provider["region"].removeprefix("the ") if c.provider["region"] == c.servers_in() else None,
            "maker": c.model["maker"].rpartition(", ")[2],
            "model": c.model["name"],
            "gpu": c.machine["gpu"],
        }
        for c, slug in columns
    }
    known = words()
    page = {
        "setups": setups,
        "strengths": strengths,
        "domains": [[key, d["name"]] for key, d in data["domains"].items()],
        "levels": strength.levels(data),
        "words": {w: known[w] for w in ("sovereign", "maker", "crowd", "month", "strength", "least")},
    }
    return fill(
        "compare.html",
        head=head,
        body="".join(body),
        against=e(data["against"]),
        replies=f"{data['replies']:,}",
        domain=e(data["domains"][first]["name"]),
        credits=credits(data, dated=True),
        data=inline(page),
    )


def tested(columns):
    names = {c.name for c, _ in columns}
    return f"{len(names)} of {len(names | {p.stem for p in guard.CONFIGS.glob('*.json')})} setups tested so far"


def inline(value):
    """Data for a script in the page, which no text in it can end early."""
    return json.dumps(value).replace("<", "\\u003c")


def ask(s):
    """The reader's own sentence, with a field for each number in it."""

    def field(match):
        key = match[1]
        x = s["inputs"][key]
        size = max(3, len(f"{x['value']:,}") + 1)
        return (
            f'<input id="{key}" name="{key}" value="{x["value"]:,}" inputmode="decimal" autocomplete="off" '
            f'aria-label="{e(x["label"])}" style="width:{size}ch">'
        )

    return re.sub(r"\{(\w+)\}", field, e(s["sentence"]))


def scenario_page(key, data, url):
    s, known = data["scenarios"][key], words()
    title, text = s["title"], f"{s['example']}. What to use, what it costs, and what nobody knows yet."

    def items(texts):
        return "".join(f"<li>{e(x)}</li>" for x in texts)

    used = ("calculated", "first", "reads", "looks")
    return fill(
        "scenario.html",
        meta=meta(title, text, f"{key}/", url),
        title=e(title),
        sentence=ask(s),
        surprises=items(s["surprises"]),
        first=items(s["first"]),
        parts="".join(f"<div><dt>{e(name_)}</dt><dd>{e(what)}</dd></div>" for name_, what in s["parts"]),
        need_why=e(s["need_why"]),
        unit=e(s["unit"]),
        work=e(s["work"]),
        credits=credits(guard.load("strength"), dated=True),
        sources="".join(f'<li><a href="{e(address)}">{e(label)}</a></li>' for label, address in s["sources"])
        + "".join(
            f'<li><a href="{e(address)}">Prices of {e(seller)}</a>, read {e(day)}</li>'
            for seller, address, day in sorted(
                {(o["seller"], o["source"], o["read_on"]) for o in data["options"] if o["kind"] == "hosted"}
            )
        ),
        data=inline(data | {"scenario": key, "scenarios": {key: s}, "words": {w: known[w] for w in used}}),
    )


def difference(tasks):
    return f"{abs(tasks)} {'more' if tasks > 0 else 'fewer'} task{'' if abs(tasks) == 1 else 's'}"


def lessons(best, offers, finished, minimum):
    """What the chart shows, in words. tests/test_costs.py fails when a new result or price makes one of them untrue."""
    by_name = {o["model"]: o for o in offers}
    small, strong, same = by_name[minimum], by_name["Claude Sonnet 5.6"], by_name.get(best["model"])
    out = [
        f"<b>A small frontier model costs about the same as our best rented server.</b> {e(minimum)} costs "
        f"${small['usd']:.2f} for {costs.STEPS:,} steps. The server costs ${best['usd']:.2f}, but only if it works day and night.",
        f"<b>The strongest models cost far more, and get more tasks done.</b> {e(strong['model'])} costs about "
        f"{strong['usd'] / best['usd']:.0f} times as much as the full server, and users confirmed "
        f"about {open_models.more(finished, strong['model'], best['model'])} more tasks out of 100 with it.",
    ]
    if same:
        out.append(
            f"<b>The same open model costs less as a service.</b> {e(same['seller'])} asks ${same['usd']:.2f} "
            "for the same steps."
        )
    return "".join(f"<li>{text}</li>" for text in out)


def how_busy(best, offers, listed):
    """For each service: from how many steps the rented server costs less, and how many tasks users confirmed with its model."""
    finished, day = listed["finished"]["scores"], listed["finished"]["date"]
    source = f'<a href="{e(listed["finished"]["source"])}">Arena</a>, {e(day)}'
    rows = []
    for o in sorted(offers, key=lambda o: -o["usd"]):
        steps = costs.turn(best, o)
        share = steps / best["capacity"] * 100 if steps else 100
        said = "<b>Renting is never cheaper</b><small>not even when the server does all it can</small>"
        if steps:
            busy = "less than 1%" if share < 1 else f"{share:.0f}%"
            said = (
                f"<b>Renting is cheaper above {report.number(round(steps, -3))} steps a month</b>"
                f"<small>{busy} of what the server can do</small>"
            )
        less = open_models.more(finished, best["model"], o["model"])
        many = f"{difference(less)} out of 100" if less else "as many tasks"
        note = (
            "the same model"
            if o["model"] == best["model"]
            else (f"With {e(best['model'])}, users confirmed {many} ({source})")
        )
        rows.append(
            f'<li class="{"" if steps else "never"}"><span>{e(o["model"])}<small>{note}</small></span>'
            f'<i style="--share:{share:.1f}%"></i><span>{said}</span></li>'
        )
    return "".join(rows)


def charts(best, offers, listed):
    """Cost beside strength, for a wide screen and for a phone, which has room for fewer names. Also how many each shows."""
    finished, minimum = listed["finished"]["scores"], listed["minimum"]

    def point(model, usd, kind, lines=None, **more):
        tasks = {k: (finished[model][k] - finished[minimum]["score"]) * 100 for k in ("low", "score", "high")}
        short = model.removeprefix("Claude ").removesuffix("-A3B")
        return {"model": model, "usd": usd, "kind": kind, "lines": lines or [short]} | tasks | more

    points = [point(best["model"], best["usd"], "rented", ["Rented server,", "always busy"], idle=best["usd"] * 10)]
    points += [point(o["model"], o["usd"], "open" if o["open"] else "frontier") for o in offers]
    low, high = math.floor(min(p["low"] for p in points) / 10), math.ceil(max(p["high"] for p in points) / 10)
    scale = [0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000]
    top = next(usd for usd in scale if usd >= max(p.get("idle", p["usd"]) for p in points))
    prices = [usd for usd in scale if usd <= top]
    same = {"steps": range(low * 10, high * 10 + 1, 10), "prices": prices, "compare": minimum}
    few = [p for p in points if p["model"] in (best["model"], *listed["frontier"])]
    return {
        "chart": costs.scatter(points, wide=1000, tall=560, marks=prices, **same),
        "phone": costs.scatter(
            few, wide=390, tall=620, marks=[p for p in prices if p in (0.2, 1, 10, 100, 1000)], **same
        ),
        "few": len({p["model"] for p in few}),
        "all": len({p["model"] for p in points}),
    }


def cost_and_strength(columns, published):
    """The parts of the first page about cost: the chart beside strength, and how busy a rented server must be."""
    listed = guard.load("open-models")
    finished, minimum = listed["finished"]["scores"], listed["minimum"]
    servers = [s for s in costs.rented(columns) if s["model"] in finished]
    if not servers:
        return '<section id="cost"><h2>Cost beside strength</h2><p>No server has been tested with agents yet.</p></section>'
    best = servers[0]
    level, offers = best["level"], costs.services(published, best["level"], finished)
    everything = offers + [s | {"seller": f"you, on a rented {s['gpu']}, always busy"} for s in servers]
    rows = [
        [o["model"], o["seller"], f"${o['usd']:,.2f}", costs.signed(open_models.more(finished, o["model"], minimum))]
        for o in sorted(everything, key=lambda o: o["usd"])
    ]
    pages = {}  # the oldest day, when we read a seller's prices on several
    for o in offers:
        page = o["seller"], o["price"]["source"]
        pages[page] = min(o["price"]["read_on"], pages.get(page, "9"))
    return fill(
        "costs.html",
        **charts(best, offers, listed),
        points=lessons(best, offers, finished, minimum),
        table=table(["Model", "Who runs it", f"{costs.STEPS:,} steps", "Confirmed tasks"], rows),
        minimum=e(minimum),
        rows=how_busy(best, offers, listed),
        model=e(best["model"]),
        gpu=e(best["gpu"]),
        run=e(best["slug"]),
        monthly=f"${best['monthly']:,.0f}",
        capacity=f"{best['capacity'] / 1e6:.1f} million",
        one=f"{round(best['one_agent'], -4):,.0f}",
        agents=level["users"],
        input=report.number(round(level["input_tokens"], -2)),
        again=f"{level['cached_tokens'] / level['input_tokens']:.0%}",
        output=report.number(level["output_tokens"]),
        finished=e(listed["finished"]["source"]),
        finished_day=e(listed["finished"]["date"]),
        sellers=", ".join(
            f'<a href="{e(address)}">{e(seller)}</a> (read {e(day)})'
            for (seller, address), day in sorted(pages.items())
        ),
    )


def first_page(data, columns, published, url):
    # Plain links, which the page's script replaces with the conclusions.
    links = "".join(
        f'<a class="row" href="{e(key)}/index.html"><h2>{e(s["title"])}</h2></a>'
        for key, s in data["scenarios"].items()
    )
    title = "Rent a GPU, or stay with Claude, GPT and Gemini?"
    count = tested(columns)
    text = "We rented GPUs, ran open models on them, and compared the bill for the same work with the services of AI companies."
    listed = guard.load("open-models")
    return fill(
        "index.html",
        meta=meta(title, text, "", url),
        title=e(title),
        story=e(text),
        scenarios=links,
        count=e(count),
        runs=len(list(report.RESULTS.glob("*.json"))),
        models=len({c.model["name"] for c, _ in columns}),
        found=len(open_models.close(listed, guard.load("strength"))[0]),
        minimum=e(listed["minimum"]),
        costs=cost_and_strength(columns, published),
        credits=credits(guard.load("strength"), domains={s["domain"] for s in data["scenarios"].values()}),
        data=inline(data),
    )


def comparison_page(columns, older, url):
    done = {c.name for c, _ in columns}
    waiting = [guard.configuration(p.stem) for p in sorted(guard.CONFIGS.glob("*.json")) if p.stem not in done]
    count = tested(columns)
    past = "".join(
        f'<li><a href="../{e(slug)}/index.html">{e(name(c))}, {e(c.result["date"])}</a></li>' for c, slug in older
    )
    title = "Which self-hosted AI setup fits you?"
    return fill(
        "comparison.html",
        meta=meta(title, f"Real tests on rented GPU servers: speed, load, cost and control. {count}.", "compare/", url),
        title=e(title),
        count=e(count),
        cards="".join(card(c, slug) for c, slug in columns) or "<p>Nothing has been tested yet.</p>",
        versus=side_by_side(columns) if len(columns) > 1 else "",
        waiting="".join(
            f"<li><b>{e(w['model']['name'])}, {e(w['model']['precision'].split(' (')[0])}</b>"
            f"{e(ENGINES.get(w['engine'], w['engine']))} on {e(w['machine']['gpu'])} "
            f"at {e(w['machine']['provider'].capitalize())}</li>"
            for w in waiting
        )
        or "<li>None. Every setup has a result.</li>",
        older=f"<section><h2>Earlier runs</h2><ul>{past}</ul></section>" if past else "",
    )


def ranges(finished, names, minimum, groups):
    """How many more tasks out of 100 users confirmed for each model than for `minimum`, with the margin of error, on a scale."""
    base, step = finished[minimum]["score"], 10
    shown = sorted(names, key=lambda model: -finished[model]["score"])
    points = {model: {k: (finished[model][k] - base) * 100 for k in ("low", "score", "high")} for model in shown}
    low = math.floor(min(p["low"] for p in points.values()) / step) * step
    high = math.ceil(max(p["high"] for p in points.values()) / step) * step

    def at(tasks):
        return f"{(tasks - low) / (high - low) * 100:.2f}%"

    ticks = "".join(f'<b style="left:{at(t)}">{costs.signed(t)}</b>' for t in range(low, high + 1, step))
    out = [f'<li class="scale" aria-hidden="true"><span></span><i>{ticks}</i></li>']
    for model in shown:
        p = points[model]
        note = "<small>we compare with this one</small>" if model == minimum else ""
        out.append(
            f'<li class="{groups[model]}"><span>{e(model)}{note}</span><i style="--low:{at(p["low"])};'
            f'--score:{at(p["score"])};--high:{at(p["high"])}"></i>'
            f"<b>{costs.signed(open_models.more(finished, model, minimum))}</b></li>"
        )
    return f'<ul class="ranges" style="--zero:{at(0)};--steps:{(high - low) // step}">{"".join(out)}</ul>'


def open_models_page(columns, limits, url):
    data_, listed = guard.load("strength"), guard.load("open-models")
    minimum, frontier, strong = listed["minimum"], listed["frontier"], listed["strong"]
    against = data_["against"]
    finished = listed["finished"]["scores"]
    found, chat = open_models.close(listed, data_)
    tests = {model: open_models.one_test(model, columns, listed, limits) for model in [*found, *chat]}
    limit = limits["max_run_cost_usd"]

    def row(model, says):
        m, test = listed["models"][model], tests[model]
        cost, server = test["cost"], e(test["server"])
        if test["source"]:
            server = f'<a href="{e(test["source"])}">{server}</a>'
        price = "unknown" if cost is None else f"${cost:,.2f}" if cost < 10 else f"${cost:,.0f}"
        if test["run"]:
            state = f'<a href="../{e(test["run"])}/index.html">Tested</a>'
        elif test["ready"]:
            state = "Ready to test"
        else:
            state = "Not tested" + (f"<small>Over our limit of ${limit:.2f}</small>" if cost and cost > limit else "")
        return (
            f'<tr><th class="name"><a href="{e(m["source"])}">{e(model)}</a><small>{e(m["maker"])}</small>'
            f"<small>{e(m['size'])}</small></th><td>{says}</td>"
            f"<td>{server}<small>{e(m.get('note', ''))}</small></td><td>{e(price)}</td><td>{state}</td>"
            f"<td>{e(m['license'])}<small>{e(m['limits'])}</small></td></tr>"
        )

    def behind(model):
        out = ""
        for name, tasks in open_models.gaps(finished, model, strong).items():
            many = f"{abs(tasks)} {'more' if tasks > 0 else 'fewer'}</b> than" if tasks else "as many</b> as"
            out += f'<span class="gap"><b>{many} {e(name)}</span>'
        return out

    def work(model):
        shown = strength.of(data_, model)
        cells = "".join(
            f"<td>{e(shown[d]['text'])}<small>{e(shown[d]['raw'].removeprefix(shown[d]['text'] + ', '))}</small></td>"
            for d in ("web", "general")
        )
        note = f"<small>{'Frontier model' if model in frontier else 'Open model'}</small>"
        return f'<tr class="{groups.get(model, "open")}"><th class="name">{e(model)}{note}</th>{cells}</tr>'

    def areas(model):
        names = [data_["domains"][d]["name"] for d in chat[model]]
        return f"{e(', '.join(names))}<small>At least about as strong as {e(minimum)} there</small>"

    over = sum(1 for model in found if (tests[model]["cost"] or 0) > limit)
    best = max(found, key=lambda model: finished[model]["score"])
    fewer = [-tasks for tasks in open_models.gaps(finished, best, strong).values()]
    title = "Which open models come close to frontier models?"
    text = (
        f"At agent work, no open model here reaches the strong frontier models. Out of 100 tasks, users confirmed "
        f"{min(fewer)} to {max(fewer)} fewer with the best open one, {best}, than with {', '.join(strong[:-1])} and {strong[-1]}."
    )
    groups = (
        dict.fromkeys(listed["weaker"], "weaker") | dict.fromkeys(found, "open") | dict.fromkeys(frontier, "frontier")
    )
    promised = " and ".join(
        f'<a href="{e(m["source"])}">{e(m["name"])}</a> ({e(m["maker"])})' for m in listed["promised"]
    )
    return fill(
        "open-models.html",
        meta=meta(title, text, "open-models/", url),
        title=e(title),
        story=e(text),
        ranges=ranges(finished, groups, against, groups),
        finished=e(listed["finished"]["source"]),
        finished_day=e(listed["finished"]["date"]),
        promised=promised,
        promised_day=e(listed["promised_read_on"]),
        minimum=e(minimum),
        against=e(against),
        example=-open_models.more(finished, best, against),
        best=e(best),
        rows="".join(row(m, behind(m)) for m in found),
        work="".join(work(m) for m in [*strong, *found, *chat, minimum]),
        chat="".join(row(m, areas(m)) for m in chat),
        over=over,
        count=len(found),
        limit=f"${limit:.2f}",
        prices=e(listed["price_source"]),
        prices_day=e(listed["price_date"]),
        read_on=e(max(m["read_on"] for m in listed["models"].values())),
        credits=credits(data_, dated=True, domains=[listed["rule"], *listed["also"], "web", "general"]),
    )


def build(folder=None, url=""):
    """Write every page. Returns the first page, and a page for each result by its file name."""
    folder = folder or SITE
    paths = sorted(report.RESULTS.glob("*.json"))
    results = [read(path) for path in paths]
    limits = guard.load("limits")
    published = report.published(limits)
    newest = {r["config"]: r for r in sorted(results, key=lambda r: r["started"])}
    current = list(newest.values())
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for name_ in ("style.css", "run.js", "info.js", "compare.js", "plan.js", "row.js", "scenario.js"):
        shutil.copy(WEB / name_, folder / name_)
    shown, older, pages = [], [], {}
    for path, result in zip(paths, results, strict=True):
        c = report.Column(result, current, limits)
        (folder / path.stem).mkdir()
        pages[path.stem] = folder / path.stem / "index.html"
        pages[path.stem].write_text(run_page(c, path.stem, published, url), encoding="utf-8")
        shutil.copy(path, folder / path.stem / "result.json")
        (shown if newest[result["config"]] is result else older).append((c, path.stem))
    first = folder / "index.html"
    data_ = scenarios.page_data(shown, published, limits)
    first.write_text(first_page(data_, shown, published, url), encoding="utf-8")
    others = {key: scenario_page(key, data_, url) for key in data_["scenarios"]}
    others |= {
        "compare": comparison_page(shown, older, url),
        "open-models": open_models_page(shown, limits, url),
    }
    for key, text in others.items():
        (folder / key).mkdir()
        (folder / key / "index.html").write_text(text, encoding="utf-8")
    return first, pages


# ---- publish ----


def git(*arguments):
    done = go.git(*arguments)
    if done.returncode:
        raise RuntimeError(f"git {arguments[0]}: {go.last_line(done.stderr) or go.last_line(done.stdout)}")
    return done.stdout.strip()


def publish(console):
    """Commit the results that GitHub does not have yet, and nothing else, then push. Asks first."""
    if not sys.stdin.isatty():
        raise guard.Refused("bench publish asks before it sends anything, so it needs a terminal.")
    if (branch := git("rev-parse", "--abbrev-ref", "HEAD")) != "main":
        raise guard.Refused(f"The public page is built from main, and you are on {branch}. Use: git switch main")
    state, text = go.update()
    go.line(console, "good" if state == "updated" else state, "Repository", text)
    folder = report.RESULTS.relative_to(ROOT).as_posix()
    new = git("ls-files", "--others", "--exclude-standard", "--", f"{folder}/*.json").splitlines()
    if not new:
        waiting = git("rev-list", "--count", "@{upstream}..HEAD")
        if waiting != "0":
            console.print(f"No new result, but {waiting} commits are not on GitHub yet. To send them: git push")
        else:
            console.print("Every result is on GitHub already.")
        return
    build()  # refuses a file that holds something private, or that no page can be made from
    console.print("\nThese results will be sent to GitHub:")
    for path in new:
        console.print(f"  {path}")
    console.print(
        f"The commit will show this name and address: {git('config', 'user.name')} <{git('config', 'user.email')}>\n"
        "Once the repository and its page are public, anyone can read them, and a copy may stay online after a delete.\n"
        "To look at the page first: uv run bench site\n",
        markup=False,
    )
    if not Confirm.ask("Send them", console=console, default=False):
        console.print("Nothing was sent.")
        return
    git("add", "--", *new)
    git("commit", "--quiet", "-m", f"Add {len(new)} benchmark result{'s' if len(new) > 1 else ''}", "--", *new)
    try:
        git("push", "--quiet")
    except RuntimeError as error:
        raise RuntimeError(f"The results are committed here but not sent. {error}. To try again: git push") from error
    console.print(f"Sent. If the public page is switched on, it updates in a few minutes: {REPOSITORY}/actions")

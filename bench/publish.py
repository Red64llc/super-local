"""The public pages: one for each saved result, and a first page that compares them.

`build` only writes files on this computer. `publish` sends saved results to GitHub, after asking, and a workflow there
(.github/workflows/pages.yml) builds the same pages from them. Every number comes from a result file or from config/, with
the same calculations as the report. The people, bubbles and faces are decoration, except where the page counts them.
"""

import html
import json
import re
import shutil
import sys
from string import Template

from rich.prompt import Confirm

from . import go, guard, load, report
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
    return f"{c.model['name']} on a rented {c.machine['gpu']}"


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


def prices(c, published):
    """Hosted services to compare the cost with. Another open model's price says nothing about this one."""
    return [
        {
            "name": f"The same model at {p['model'].split(' at ')[-1].split(' on ')[-1]}"
            if "same_as" in p
            else p["model"],
            "reply": report.hosted_reply(p),
            # Not "cheaper from": just after a second server is added, a cheap service can win again for a while.
            "even": c.monthly / report.hosted_reply(p) if c.break_even(p).startswith("from") else None,
        }
        for p in published["prices"]
        if p.get("same_as", c.model["name"]) == c.model["name"]
    ]


def data(c, published):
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
        "monthly": c.monthly,
        "capacity": c.replies_per_month,
        "hosted": prices(c, published),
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
        out.append(f'<g class="layer" style="--i:{i}">{shape}')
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
            f'<text x="{edge + 40}" y="{y + 15}" class="s">{e(text)}</text></g>'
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


def facts(c):
    """The judged rows of the report, as short lists."""

    def items(rows):
        out = []
        for label, value in rows:
            good = str(value).startswith("yes")
            sign = f'<i class="{"good" if good else "bad"}">{"✓" if good else "✗"}</i>'
            detail = str(value).partition(", ")[2] or (str(value)[3:].strip(" ()") if good else "")
            out.append(f"<li>{sign}<span>{e(label)}{f'<small>{e(detail)}</small>' if detail else ''}</span></li>")
        return f"<ul>{''.join(out)}</ul>"

    def home(region):
        return report.yes(c.provider["region"] == region == c.servers_in())

    second = f"yes, {', '.join(sorted(c.other_providers))}" if c.other_providers else "no, not yet"
    return (
        f"<div><h3>Who can read your data?</h3><p>{e(c.provider['who_reads'][3:])}.</p>"
        f"{items(c.provider['security'].items())}</div>"
        "<div><h3>Is it in your own region?</h3>"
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
    head = "".join(f"<th>{e(h)}</th>" for h in header)
    body = "".join("<tr>" + "".join(f"<td>{e(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def all_numbers(c):
    n = report.number
    rows = [
        [
            workload,
            s["users"],
            f"{s['failed']} of {s['requests']}",
            f"{s['within_limits']:.0%} of {s['judged']}",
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
        f'Its maker reports <a href="{e(score["source"])}">{score["score"]} on {e(scores["test"])}</a> '
        f"(read {score['read_on']}), with reasoning on, which we switch off or keep low."
    )


# ---- the pages ----


def fill(template, **values):
    return Template((WEB / template).read_text()).substitute(values, repository=REPOSITORY)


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
        data=json.dumps(data(c, published)).replace("<", "\\u003c"),
        limit_s=f"{load.FIRST_TOKEN_S:g}",
        share=f"{load.SHARE:.0%}",
        limit_ms=f"{load.PER_TOKEN_S * 1000:.0f}",
        stopwatch=stopwatch(c),
        monthly=f"${c.monthly:,.0f}",
        standard=f"{report.STANDARD_INPUT:,} tokens in and {report.STANDARD_OUTPUT} out",
        facts=facts(c),
        complexity=c.provider["complexity"],
        recovery=f"{(c.result['machine_ready_s'] + c.result['model_start_s']) / 60:.0f}",
        network=f"up to {trip / 1000:.2f} s" if trip else "an unmeasured amount",
        quality=quality(c, published),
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
        ("Chats at once", c.load().partition(":")[0]),
        ("First word, one user", report.seconds(c.speed("chat", "first_answer_s_p50"))),
        ("A month, nonstop", f"${c.monthly:,.0f}"),
    ]
    people = "<i></i>" * (best["users"] if best else 0)
    return (
        f'<a class="card" href="{e(slug)}/index.html"><h2>{e(name(c))}</h2>'
        f"<p>{e(ENGINES.get(c.config['engine'], c.config['engine']))}, {e(c.model['precision'].split(' (')[0])}, "
        f"{e(c.provider['company'])}</p><div class='people' aria-hidden='true'>{people}</div>"
        f"<dl>{''.join(f'<div><dt>{e(k)}</dt><dd>{e(v)}</dd></div>' for k, v in figures)}</dl>"
        f"<p>{e(story(c))}</p><b>Open the report</b></a>"
    )


def first_page(columns, older, url):
    tested = {c.name for c, _ in columns}
    waiting = [guard.configuration(p.stem) for p in sorted(guard.CONFIGS.glob("*.json")) if p.stem not in tested]
    count = f"{len(tested)} of {len(tested) + len(waiting)} setups tested so far"
    past = "".join(
        f'<li><a href="{e(slug)}/index.html">{e(name(c))}, {e(c.result["date"])}</a></li>' for c, slug in older
    )
    title = "Which self-hosted AI setup fits you?"
    return fill(
        "index.html",
        meta=meta(title, f"Real tests on rented GPU servers: speed, load, cost and control. {count}.", "", url),
        title=e(title),
        count=e(count),
        cards="".join(card(c, slug) for c, slug in columns) or "<p>Nothing has been tested yet.</p>",
        waiting="".join(
            f"<li><b>{e(w['model']['name'])}, {e(w['model']['precision'].split(' (')[0])}</b>"
            f"{e(ENGINES.get(w['engine'], w['engine']))} on {e(w['machine']['gpu'])} "
            f"at {e(w['machine']['provider'].capitalize())}</li>"
            for w in waiting
        )
        or "<li>None. Every setup has a result.</li>",
        older=f"<section><h2>Earlier runs</h2><ul>{past}</ul></section>" if past else "",
    )


def build(folder=None, url=""):
    """Write every page. Returns the first page, and a page for each result by its file name."""
    folder = folder or SITE
    paths = sorted(report.RESULTS.glob("*.json"))
    results = [read(path) for path in paths]
    limits, published = guard.load("limits"), guard.load("published")
    newest = {r["config"]: r for r in sorted(results, key=lambda r: r["started"])}
    current = list(newest.values())
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for name_ in ("style.css", "run.js"):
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
    first.write_text(first_page(shown, older, url), encoding="utf-8")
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

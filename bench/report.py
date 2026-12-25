"""The report: one column per configuration, one row per question a buyer asks. No overall score."""

import json
import math

from . import guard, load, strength
from .paths import RESULTS

HOURS_PER_MONTH = 730
STANDARD_INPUT, STANDARD_OUTPUT = 1000, 500  # tokens in a standard reply
VOLUMES = (10_000, 100_000, 1_000_000)
UNKNOWN = "not measured"


def number(value, digits=0):
    return "-" if value is None else f"{value:,.{digits}f}"


def seconds(value):
    return UNKNOWN if value is None else f"{value:.1f} s"


def yes(value):
    return "yes" if value else "no"


def table(header, rows):
    return (
        ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        + ["| " + " | ".join(r) + " |" for r in rows]
        + [""]
    )


def latest():
    """The newest result of each configuration."""
    found = {}
    for path in RESULTS.glob("*.json"):
        r = json.loads(path.read_text())
        if r["config"] not in found or r["started"] > found[r["config"]]["started"]:
            found[r["config"]] = r
    return [found[name] for name in sorted(found)]


class Column:
    """One configuration with everything the report says about it."""

    def __init__(self, result, results, limits):
        self.result = result
        self.name = result["config"]
        self.config = guard.configuration(self.name)
        self.machine, self.model = self.config["machine"], self.config["model"]
        self.provider = guard.load("providers")[self.machine["provider"]]
        self.steps = result["workloads"].get("chat", [])
        passed = [s for s in self.steps if s["within_limits"] >= load.SHARE]
        self.best = passed[-1] if passed else None
        self.monthly = guard.usd(
            self.machine["price_per_hour"] * HOURS_PER_MONTH
            + self.provider["storage_gb_month"] * guard.disk_gb([self.config]),
            self.machine["currency"],
            limits,
        )
        self.replies_per_month = self.best["requests_per_s"] * 3600 * HOURS_PER_MONTH if self.best else None
        others = [guard.configuration(r["config"]) for r in results]
        self.other_providers = {
            other["machine"]["provider"]
            for other in others
            if (other["model"]["name"], other["engine"]) == (self.model["name"], self.config["engine"])
        } - {self.machine["provider"]}

    def cost(self, volume):
        if not self.replies_per_month:
            return UNKNOWN
        machines = math.ceil(volume / self.replies_per_month)
        return f"${self.bill(volume):,.0f}" + (f" ({machines} machines)" if machines > 1 else "")

    def bill(self, volume):
        """Dollars a month for this many replies, or None if no number of users was served well."""
        return math.ceil(volume / self.replies_per_month) * self.monthly if self.replies_per_month else None

    def break_even(self, price):
        if not self.replies_per_month:
            return UNKNOWN
        volume = self.monthly / hosted_reply(price)
        capacity = self.replies_per_month
        if volume >= capacity:
            return "never"
        # A machine more costs as much as a full one while it is still nearly empty. So just past what the machines can
        # serve, the hosted service can be cheaper again. This is the largest number of machines where that happens.
        machines = math.ceil(1 / (1 - volume / capacity)) - 1
        if machines <= 1:
            return f"from {volume:,.0f}"
        return f"from {volume:,.0f} to {capacity:,.0f}, and always from {machines * volume:,.0f}"

    def speed(self, workload, field):
        levels = self.result["workloads"].get(workload)
        return levels[0][field] if levels else None

    def answer(self, workload):
        value = self.speed(workload, "first_answer_s_p50")
        missing = self.speed(workload, "without_answer")
        slow = self.speed(workload, "first_token_s_p95")
        return (
            seconds(value)
            + (
                f", over our limit of {load.FIRST_TOKEN_S:g} s for {load.SHARE:.0%} of requests"
                if slow and slow > load.FIRST_TOKEN_S
                else ""
            )
            + (f" ({missing} replies ended before an answer)" if missing else "")
        )

    def router(self, users, field, scale, unit, digits=0):
        """The value without the router, and the difference it made."""
        levels = [self.result["workloads"].get(w, []) for w in ("without-router", "with-router")]
        values = [next((x[field] for x in steps if x["users"] == users), None) for steps in levels]
        if None in values:
            return UNKNOWN
        without, routed = (v * scale for v in values)
        return f"{routed - without:+,.{digits}f} {unit} (from {without:,.{digits}f})".replace("  ", " ")

    def servers_in(self):
        """The region where this test really ran. Runpod's data centers are named US-TX-3, EU-RO-1 or EUR-IS-1."""
        place = (self.result["location"] or "").lower()
        regions = {"us-": "the US", "eu": "Europe", "fr-": "Europe"}
        return next((region for start, region in regions.items() if place.startswith(start)), None)

    def fact(self, name):
        return self.result["facts"].get(name) or "unknown"

    def load(self):
        if not self.steps:
            return UNKNOWN
        if not self.best:
            return "0: too slow even for 1"
        return f"{self.best['users']}" + (
            " or more"
            if self.best is self.steps[-1] and self.best["users"] == max(guard.load("workloads")["chat"]["users"])
            else ""
        )


def published(limits):
    """config/published.json, with the prices of sellers that bill in euros turned into dollars."""
    data = guard.load("published")
    for price in data["prices"]:
        for key in [k for k in price if k.startswith("eur_")]:
            price["usd_" + key.removeprefix("eur_")] = guard.usd(price[key], "EUR", limits)
    return data


def hosted_reply(price):
    return (STANDARD_INPUT * price["usd_per_million_input"] + STANDARD_OUTPUT * price["usd_per_million_output"]) / 1e6


def section(title, columns, rows):
    cells = [[label, *(value(c) for c in columns)] for label, value in rows]
    return [f"### {title}", "", *table(["", *(c.name for c in columns)], cells)]


def scorecard(columns, published):
    out = ["## Scorecard", "", "There is no overall score, because each reader weighs the rows differently.", ""]
    out += section(
        "Cost (calculated)",
        columns,
        [
            *((f"$ per month for {v:,} replies", lambda c, v=v: c.cost(v)) for v in VOLUMES),
            ("Money needed up front", lambda c: "none, rented by the hour"),
            *(
                (f"Cheaper than {p['model']}, replies per month", lambda c, p=p: c.break_even(p))
                for p in published["prices"]
                if "same_as" not in p
            ),
            (
                "Cheaper than the same model as a hosted service",
                lambda c: next(
                    (c.break_even(p) for p in published["prices"] if p.get("same_as") == c.model["name"]),
                    "no price found",
                ),
            ),
        ],
    )
    out += [
        f"A standard reply is {STANDARD_INPUT:,} tokens in and {STANDARD_OUTPUT} out. The machine runs all month and "
        "gets a twin when one cannot serve the volume. A new twin is nearly empty but costs the full price, so a hosted "
        "service can be cheaper again for a while. That assumes replies spread evenly over the month, which is "
        "optimistic. How many replies a machine can serve comes from the short chat test, whose requests can be a little "
        "shorter than the standard reply (see Tokens in below), which is also slightly optimistic. Staff time and tax "
        "are not included.",
        "",
    ]
    out += section(
        "Speed for one user (measured)",
        columns,
        [
            ("Short chat: answer starts", lambda c: c.answer("chat")),
            ("Short chat: reply of about 500 tokens complete", lambda c: seconds(c.speed("chat", "latency_s_p50"))),
            ("Long document: answer starts", lambda c: c.answer("document")),
            ("Long document: reply complete", lambda c: seconds(c.speed("document", "latency_s_p50"))),
            ("Next question on that document: answer starts", lambda c: c.answer("document-again")),
            ("Coding chat that keeps growing: answer starts", lambda c: c.answer("coding")),
            (
                "Network delay included in these times, at most",
                lambda c: f"{c.result['round_trip_ms'] / 1000:.2f} s" if c.result["round_trip_ms"] else UNKNOWN,
            ),
            ("Linux kernel of the machine", lambda c: c.fact("Linux kernel")),
            ("NVIDIA driver of the machine", lambda c: c.fact("GPU driver")),
        ],
    )
    out += [
        "The network delay is the time of a tiny request from the computer that ran the test to the machine and back. "
        "It depends on how far apart they are, not on the configuration.",
        "",
        "The kernel and the driver belong to the machine, not to our software, and may differ between providers. "
        "A small difference in speed or load between two machines can come from them.",
        "",
    ]
    out += section(
        "Load (measured)",
        columns,
        [
            ("Most requests at once within the limits", lambda c: c.load()),
            (
                "Failed requests at that step",
                lambda c: f"{c.best['failed']} of {c.best['requests']}" if c.best else "-",
            ),
            ("Replies per hour at that step", lambda c: number(c.best["requests_per_s"] * 3600) if c.best else "-"),
        ],
    )
    out += [
        "Measured with the short chat only. "
        f"Limits: the first token within {load.FIRST_TOKEN_S} seconds, then at most {load.PER_TOKEN_S * 1000:.0f} ms per token, "
        f"both met by {load.SHARE:.0%} of requests. Requests at once are not employees: one person rarely waits for a reply all day.",
        "",
    ]
    if any("with-router" in c.result["workloads"] for c in columns):
        out += section("What a router adds (measured)", columns, router_rows())
        out += [
            "A router (LiteLLM) gives applications one fixed address while the model, engine or provider behind it changes. "
            "Both ways were measured on the same machine in the same session, without the database that a full router uses. "
            "A small or negative difference can be chance.",
            "",
        ]
    if any("agents" in c.result["workloads"] for c in columns):
        out += agents(columns)
    out += section(
        "Recovery (measured)",
        columns,
        [
            (
                "From no machine to a working service",
                lambda c: f"{(c.result['machine_ready_s'] + c.result['model_start_s']) / 60:.0f} minutes",
            ),
        ],
    )
    out += section(
        "Data security (judged)",
        columns,
        [
            ("Who is able to read the data", lambda c: c.provider["who_reads"]),
            *(
                (check, lambda c, check=check: c.provider["security"][check])
                for check in columns[0].provider["security"]
            ),
        ],
    )
    out += [
        "A: only your own team. B: the provider could. C: the provider handles your text as part of the service.",
        "",
    ]
    out += section(
        "Sovereignty (judged)",
        columns,
        [
            *(
                (
                    f"For a {place} company: servers and provider both in {region}",
                    lambda c, region=region: yes(c.provider["region"] == region == c.servers_in()),
                )
                for region, place in (("the US", "US"), ("Europe", "European"))
            ),
            ("Location of the servers in this test", lambda c: c.result["location"] or "unknown"),
            ("Company", lambda c: c.provider["company"]),
            ("Law", lambda c: c.provider["law"]),
            ("Certificates", lambda c: c.provider["certificates"]),
            ("Maker of the model", lambda c: c.model["maker"]),
        ],
    )
    out += section(
        "Lock-in (judged)",
        columns,
        [
            ("Model can be downloaded and run elsewhere", lambda c: "yes"),
            ("License allows commercial use", lambda c: f"yes ({c.model['license']})"),
            ("Applications connect in a widely used format", lambda c: "yes (OpenAI's chat format)"),
            (
                "Same model and engine tested at a second provider",
                lambda c: f"yes ({', '.join(sorted(c.other_providers))})" if c.other_providers else "not yet",
            ),
            ("Can leave within a month without a penalty", lambda c: c.provider["leave"]),
        ],
    )
    out += section(
        "Complexity (judged)",
        columns,
        [
            ("Level, 1 to 5", lambda c: str(c.provider["complexity"])),
            ("Hours to set up, and per month to maintain", lambda c: "not logged yet"),
        ],
    )
    out += [
        "Level 1: only an account and a key. 2: the model and its server. 3: also the operating system. "
        "4: also the hardware. 5: several machines working together.",
        "",
    ]
    return out


def router_rows():
    rows = []
    for users in guard.load("workloads")["router"]["users"]:
        at = f"with {users} at once" if users > 1 else "for one user"
        rows += [
            (f"First token, {at}", lambda c, u=users: c.router(u, "first_token_s_p50", 1000, "ms")),
            (f"First token for 95% of requests, {at}", lambda c, u=users: c.router(u, "first_token_s_p95", 1000, "ms")),
            (f"Each token after that, {at}", lambda c, u=users: c.router(u, "per_token_s_p50", 1000, "ms", 1)),
        ]
    users = guard.load("workloads")["router"]["users"][-1]
    return [*rows, (f"Replies per hour, with {users} at once", lambda c: c.router(users, "requests_per_s", 3600, ""))]


def models(columns, published):
    scores, rows = published["scores"], []
    for m in {c.model["name"]: c.model for c in columns}.values():
        score = scores["by_model"].get(m["name"])
        text = (
            f"[{score['score']}]({score['source']}), read {score['read_on']}" if score else "not published on this test"
        )
        rows.append([m["name"], m["maker"], m["license"], text])
    return [
        "## The models",
        "",
        *table(["Model", "Maker", "License", f"{scores['test']} score"], rows),
        f"{scores['note']}.",
        "",
        *strengths({c.model["name"] for c in columns}),
        "**This report does not test whether the model is good enough for your work. Try it on your own tasks first.**",
        "",
    ]


def strengths(names):
    """Public scores that others measured, by domain."""
    data = guard.load("strength")
    shown = {name: strength.of(data, name) for name in sorted(names)}
    rows = [
        [name, *(f"{s['text']} ({s['note']})" if s["note"] else s["text"] for s in domains.values())]
        for name, domains in shown.items()
    ]
    credit = " and ".join(f"[{s['name']}]({s['url']}), {s['license']}" for s in data["sources"].values())
    return [
        *table(["Strength, measured by others", *(d["name"] for d in data["domains"].values())], rows),
        f"Sources: {credit}. The votes out of 100 are our estimate from the scores. They are for the full model, mostly with "
        "reasoning on, so expect less from a smaller file with reasoning off.",
        "",
    ]


def details(columns):
    out = ["## What was tested", ""]
    out += table(
        ["Configuration", "Why", "GPU", "Engine", "Model file", "Precision", "Date", "Rental cost, $ (estimate)"],
        [
            [
                c.name,
                c.config["purpose"],
                c.machine["gpu"],
                f"{c.config['engine']} {c.result['engine_version']}",
                c.model["source"],
                c.model["precision"],
                c.result["date"],
                number(c.result["run_cost_usd"], 2),
            ]
            for c in columns
        ],
    )
    out += [
        "Configurations tested in the same rental show the cost of the whole rental.",
        "",
        "## Detailed measurements",
        "",
    ]
    for workload in dict.fromkeys(w for c in columns for w in c.result["workloads"]):
        rows = []
        for c in columns:
            for x in c.result["workloads"].get(workload, []):
                rate = x["total_tokens_per_s"]
                rows.append(
                    [
                        c.name,
                        str(x["users"]),
                        f"{x['failed']}/{x['requests']}",
                        "-" if workload == "agents" else f"{x['within_limits']:.0%} of {x['judged']}",
                        number(x["first_token_s_p50"], 2),
                        number(x["first_token_s_p95"], 2),
                        number(x["first_answer_s_p50"], 2),
                        number(x["per_token_s_p50"] and 1000 * x["per_token_s_p50"], 1),
                        number(x["per_token_s_p95"] and 1000 * x["per_token_s_p95"], 1),
                        number(rate, 1),
                        number(x["input_tokens"]),
                        number(x["output_tokens"]),
                        number(c.monthly / (rate * 3600 * HOURS_PER_MONTH) * 1e6 if rate else None, 2),
                    ]
                )
        out += [f"### {workload}", ""]
        out += table(
            [
                "Configuration",
                "Users",
                "Failed",
                "Within the limits",
                "First token, median s",
                "First token, 95% s",
                "First answer word, median s",
                "Per token, median ms",
                "Per token, 95% ms",
                "Tokens/s, all users",
                "Tokens in",
                "Tokens out",
                "$ per million output tokens",
            ],
            rows,
        )
    out += [
        "The last column assumes the machine stays exactly this busy all month, so it flatters rented machines.",
        "",
        "## The machines",
        "",
    ]
    facts = list(dict.fromkeys(f for c in columns for f in c.result["facts"]))
    out += table(
        ["", *(c.name for c in columns)],
        [[f, *(c.fact(f) for c in columns)] for f in facts]
        + [["Tiny request there and back, ms", *(number(c.result["round_trip_ms"], 1) for c in columns)]],
    )
    return out


def sources(columns, published):
    out = ["## Prices and sources", "", "Hosted services:", ""]
    out += table(
        ["Service", "$ per million tokens in", "$ per million tokens out", "$ per 1,000 standard replies", "Read on"],
        [
            [
                f"[{p['model']}]({p['source']})",
                number(p["usd_per_million_input"], 2),
                number(p["usd_per_million_output"], 2),
                number(1000 * hosted_reply(p), 2),
                p["read_on"],
            ]
            for p in published["prices"]
        ],
    )
    out += ["Rented machines:", ""]
    out += table(
        ["Machine", "Price per hour", "Price read on", "Source"],
        [
            [n, f"{m['price_per_hour']} {m['currency']}", m["price_date"], m["price_source"]]
            for n, m in {c.config["machine_name"]: c.machine for c in columns}.items()
        ],
    )
    out += [
        "Providers: "
        + " · ".join(
            f"{name} [{i}]({url})"
            for name, p in guard.load("providers").items()
            if any(c.machine["provider"] == name for c in columns)
            for i, url in enumerate([*p["sources"], p["storage_source"]], 1)
        ),
        "",
    ]
    return out


def spent():
    """What the tests cost, apart from what is only held back for runs that were never settled."""
    held = guard.reserved()
    text = f"Total spent on tests so far: ${sum(guard.ledger().values()) - sum(held.values()):.2f} (estimate)."
    if held:
        text += (
            f" Another ${sum(held.values()):.2f} is held back at the worst case, because these runs are not confirmed as "
            f"deleted: {', '.join(held)}. `uv run bench down` settles them."
        )
    return text


def most_agents(result):
    """The step with the most agents at once and no failure. None if there is none."""
    return next((s for s in reversed(result["workloads"].get("agents", [])) if load.good("agents", s)), None)


def steps_an_hour(level):
    """Of all agents together. Not shown after a failure: the agents that gave up never got to their longest texts."""
    return "-" if level["failed"] else number(level["requests_per_s"] * 3600)


def agents_story(result, config):
    """What the test with agents showed, in one or two sentences."""
    best, last = most_agents(result), result["workloads"]["agents"][-1]
    text = "Not even one agent finished its job."
    if best:
        n = best["users"]
        text = (
            f"{n} agent{'s' if n > 1 else ''} at once worked without a failure, "
            f"and finished {steps_an_hour(best)} steps an hour."
        )
    if not last["failed"]:
        return text
    text += f" With {last['users']}, {last['failed']} of {last['requests']} steps failed."
    room, longest = result.get("context_tokens"), last["peak_input_tokens"]
    if config["engine"] == "llama.cpp" and room and longest:  # the only engine whose users share one room
        used = last["users"] * (longest + last["output_tokens"])
        if used > 0.9 * room:
            text += (
                f" The likely reason is a setting, not the speed of the card: the engine was started with room for {room:,} "
                f"tokens, shared by all agents, and their texts had grown to about {longest:,} tokens each."
            )
    return text


def agents(columns):
    """What a server gets done for programs that take many steps, for each number of them at once."""
    job = guard.load("workloads")["agents"]
    rows = []
    for c in columns:
        for s in c.result["workloads"].get("agents", []):
            rate, again = s["requests_per_s"], s["cached_tokens"]
            rows.append(
                [
                    c.name,
                    str(s["users"]),
                    steps_an_hour(s),
                    seconds(s["latency_s_p50"]),
                    number(None if again is None else (s["input_tokens"] - again) * rate),
                    number(None if again is None else again * rate),
                    number(s["total_tokens_per_s"]),
                    f"{s['failed']} of {s['requests']}",
                    number(s["peak_input_tokens"]),
                ]
            )
    head = [
        "Configuration",
        "Agents at once",
        "Steps finished per hour",
        "One step, median",
        "New tokens read per second",
    ]
    head += ["Tokens read again per second", "Tokens written per second", "Failed steps", "Longest text, tokens"]
    return [
        "## Agents at work (measured)",
        "",
        *table(head, rows),
        *(
            f"- **{c.name}:** {agents_story(c.result, c.config)}"
            for c in columns
            if c.result["workloads"].get("agents")
        ),
        "",
        f"Each agent does one job of {job['steps']} steps. Every step sends the whole job so far again, and adds a new text. "
        "The engine can remember what it has read before: those tokens count as read again. The test stops at the first "
        f"failure, or when more agents finish less than {load.GAIN - 1:.0%} more. Real jobs are often longer, and pause "
        "between steps while a program runs. More agents may fit if the engine is started with room for more text.",
        "",
    ]


def build():
    results = latest()
    limits = guard.load("limits")
    prices = published(limits)
    columns = [Column(r, results, limits) for r in results]
    out = [
        "# Which configuration fits?",
        "",
        spent(),
        "",
    ]
    if columns:
        out += scorecard(columns, prices) + models(columns, prices) + details(columns) + sources(columns, prices)
    else:
        out += ["Nothing has been tested yet.", ""]
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / "report.md"
    path.write_text("\n".join(out))
    return path

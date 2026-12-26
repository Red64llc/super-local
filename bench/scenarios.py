"""The scenarios on the first page: what someone wants to do, and what each option would cost for it.

config/scenarios.json holds each scenario: the question, the reader's numbers, how much text the work takes and where that
figure comes from. This module adds what we know about each option: prices, public strength scores, and the speeds of our
own runs. The page's script (plan.js) does the sums, because the reader can change every number.

A new scenario needs no code, only another entry in that file.
"""

from . import guard, report, strength

LOOK_AFTER = {
    1: "Only an account and a key",
    2: "The model and its server software",
    3: "The model, its server software and the operating system",
}


def speeds(c):
    """Tokens a second that one server reads, reads again and writes, from the measured result. None if a test is missing."""
    tests = [c.result["workloads"].get(name) for name in ("document", "document-again")]
    if not c.best or not all(tests):
        return None
    read, again = (t[0]["input_tokens"] / t[0]["first_token_s_p50"] for t in tests)
    return {
        "read": read,
        "again": again,
        "write": max(s["requests_per_s"] * s["output_tokens"] for s in c.steps),
        "write_waiting": c.best["requests_per_s"] * c.best["output_tokens"],
        "first": tests[0][0]["first_answer_s_p50"],
    }


def own(columns, limits):
    """The setups we know a speed for: tested, or not tested yet but the same GPU, model and precision was at another provider."""

    def precision(c):
        return c["model"]["precision"].partition(" (")[0]

    out = []
    for path in sorted(guard.CONFIGS.glob("*.json")):
        config = guard.configuration(path.stem)
        same = [
            (c, slug)
            for c, slug in columns
            if (c.model["name"], precision(c.config), c.machine["gpu"])
            == (config["model"]["name"], precision(config), config["machine"]["gpu"])
        ]
        found = next((x for x in same if x[0].name == path.stem), same[0] if same else None)
        if not found or not (speed := speeds(found[0])):
            continue
        if found[0].name != path.stem and found[0].machine["provider"] == config["machine"]["provider"]:
            continue  # only another engine, whose speed we don't know, and the reader sees the tested one already
        provider = guard.load("providers")[config["machine"]["provider"]]
        hourly = guard.usd(
            config["machine"]["price_per_hour"]
            + provider["storage_gb_month"] * guard.disk_gb([config]) / report.HOURS_PER_MONTH,
            config["machine"]["currency"],
            limits,
        )
        out.append(
            {
                "id": path.stem,
                "kind": "own",
                "model": config["model"]["name"],
                "seller": provider["company"].partition(",")[0],
                "gpu": config["machine"]["gpu"],
                "precision": precision(config),
                "hourly": hourly,
                "country": provider["country"],
                "look_after": LOOK_AFTER[provider["complexity"]],
                "speed": speed,
                "tested": found[0].name == path.stem,
                "same_engine": found[0].config["engine"] == config["engine"],
                "report": found[1],
            }
        )
    return out


def hosted(published):
    out = []
    for i, p in enumerate(published["prices"]):
        prices = {k.removeprefix("usd_per_million_"): v for k, v in p.items() if k.startswith("usd_per_million_")}
        long = p.get("long_prompts", {})
        out.append(
            {
                "id": f"hosted-{i}",
                "kind": "hosted",
                "model": p.get("same_as", p["model"]),
                "seller": p["seller"],
                "price": prices,
                "long": {k.removeprefix("usd_per_million_"): v for k, v in long.items() if k != "over"} or None,
                "over": long.get("over"),  # tokens in one request, from which the higher prices count
                "country": p["company"] if p["company"] == p["servers"] else None,
                "look_after": LOOK_AFTER[1],
                "source": p["source"],
                "read_on": p["read_on"],
            }
        )
    return out


def like(scores, model, levels):
    """The strength of a model in words: the well-known model with the closest score, and how the two compare."""
    mine = scores[model]
    name = min((n for n in levels if n != model), key=lambda n: abs(scores[n]["score"] - mine["score"]))
    other = scores[name]
    if mine["low"] > other["high"]:
        return f"stronger than {name}"
    if mine["high"] < other["low"]:
        return f"weaker than {name}"
    return f"about as strong as {name}"


def page_data(columns, published, limits):
    """Everything plan.js needs: the scenarios and the options, with the strength of each model where a score exists."""
    data = guard.load("strength")
    scenarios = guard.load("scenarios")["scenarios"]
    options = own(columns, limits) + hosted(published)
    levels = {key: [name for name, _ in found] for key, found in strength.levels(data).items()}
    makers = {m["name"]: m["maker"] for m in guard.load("models").values()}  # the open models we have a setup for
    for option in options:
        option["maker"] = makers.get(option["model"])
        option["strength"] = {}
        for domain in sorted({s["domain"] for s in scenarios.values()}):
            scores = data["scores"][domain]
            if score := scores.get(option["model"]):
                shown = {k: score[k] for k in ("low", "score", "high")}
                option["strength"][domain] = shown | {"like": like(scores, option["model"], levels[domain])}
    return {
        "scenarios": scenarios,
        "options": options,
        "levels": {
            s["domain"]: [[name, data["scores"][s["domain"]][name]["low"]] for name in levels[s["domain"]]]
            for s in scenarios.values()
        },
        "hours": report.HOURS_PER_MONTH,
    }

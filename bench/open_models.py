"""The open models that come close to frontier models, so the ones worth a test.

config/open-models.json holds what their makers say (size, license, the server they need) and the rule. The scores are in
config/strength.json, so `bench scores` can move a model in or out of the list. Being on the list starts no test.
"""

from . import guard


def at_least(scores, model, minimum):
    """Whether a model is as strong as another, or stronger, within the margin of error. The same rule as in plan.js."""
    return model in scores and scores[model]["high"] >= scores[minimum]["low"]


def beside(scores, finished, model, minimum, frontier):
    """How a model that passes compares with the models of the frontier labs, in words.

    A frontier model counts as stronger only if both its score and the tasks it finishes say so."""
    if scores[model]["low"] <= scores[minimum]["high"]:
        return f"About as strong as {minimum}"
    above = [name for name in frontier if all(s[name]["low"] > s[model]["high"] for s in (scores, finished))]
    weaker = f", weaker than {min(above, key=lambda name: scores[name]['score'])}" if above else ""
    return f"Stronger than {minimum}{weaker}"


def more(finished, model, minimum):
    """How many more tasks out of 100 a model finishes than another, by the users' own word. Arena publishes each model's
    difference from the average model, as a share of tasks, so the average drops out."""
    return round((finished[model]["score"] - finished[minimum]["score"]) * 100)


def close(listed, strength):
    """The models that pass the rule, strongest first, and those that pass only for chat."""
    scores, minimum = strength["scores"], listed["minimum"]
    found = [name for name in listed["models"] if at_least(scores[listed["rule"]], name, minimum)]
    found.sort(key=lambda name: -scores[listed["rule"]][name]["score"])
    chat = {
        name: areas
        for name in listed["models"]
        if name not in found and (areas := [d for d in listed["also"] if at_least(scores[d], name, minimum)])
    }
    return found, chat


def one_test(name, columns, listed, limits):
    """The server for this model, where that is written, the most an hour of tests can cost, and the page of our newest run.

    Our own setup counts first, because it runs a smaller file of the model. Otherwise it is the server its maker or the
    engine names, at the price of one card times their number."""
    hours, model = 1 + guard.TEARDOWN_HOURS, listed["models"][name]
    ready = [guard.configuration(path.stem) for path in sorted(guard.CONFIGS.glob("*.json"))]
    ready = {c["name"]: c for c in ready if c["model"]["name"] == name}
    runs = {c.name: (c, slug) for c, slug in columns if c.model["name"] == name}
    if ready:
        cost = {key: guard.hourly_usd(c["machine"], limits) * hours for key, c in ready.items()}
        best = min(runs or ready, key=cost.get)
        machine = ready[best]["machine"]
        server = f"1 GPU: {machine['gpu']}, {machine['vram_gb']} GB"
        return {
            "server": server,
            "source": None,
            "cost": cost[best],
            "run": runs[best][1] if runs else None,
            "ready": True,
        }
    out = {"server": "unknown", "source": None, "cost": None, "run": None, "ready": False}
    if "gpu" in model:
        card = listed["gpus"][model["gpu"]]
        out["server"] = (
            f"{model['count']} GPU{'s' if model['count'] > 1 else ''}: {model['gpu']}, {model['count'] * card['vram_gb']:,} GB"
        )
        out |= {"source": model["server_source"], "cost": model["count"] * card["price_per_hour"] * hours}
    return out

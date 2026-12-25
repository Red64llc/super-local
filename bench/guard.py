"""Spending limits. Nothing paid starts unless the worst case fits inside them."""

import json
import time

from .paths import CONFIG, CONFIGS, RESULTS

RESERVED = ", reserved"  # ends the note of a ledger entry that is a worst case, not a cost
TEARDOWN_HOURS = 0.5  # allowance for a slow delete
STORAGE_PER_HOUR = 0.10  # allowance for disk and address, in the machine's currency


class Refused(Exception):
    pass


def load(name):
    return json.loads((CONFIG / f"{name}.json").read_text())


def pick(name, key):
    items = load(name)
    if key not in items:
        raise Refused(f"Unknown {name[:-1]} '{key}'. Known: {', '.join(items)}")
    return items[key]


def configuration(name):
    """A configuration with its machine and model filled in."""
    known = sorted(p.stem for p in CONFIGS.glob("*.json"))
    if name not in known:
        raise Refused(f"Unknown configuration '{name}'. Known: {', '.join(known)}")
    c = json.loads((CONFIGS / f"{name}.json").read_text())
    return c | {
        "name": name,
        "machine_name": c["machine"],
        "machine": pick("machines", c["machine"]),
        "model_name": c["model"],
        "model": pick("models", c["model"]),
    }


def usd(amount, currency, limits):
    if currency == "USD":
        return amount
    rate = limits.get("eur_to_usd")
    if currency != "EUR" or not rate:
        raise Refused(f"Set eur_to_usd in config/limits.json to price a machine billed in {currency}.")
    return amount * rate


def hourly_usd(machine, limits):
    return usd(machine["price_per_hour"] + STORAGE_PER_HOUR, machine["currency"], limits)


def entries():
    """The latest ledger entry of each run, by run id."""
    path = RESULTS / "ledger.jsonl"
    lines = path.read_text().splitlines() if path.exists() else []
    return {entry["run"]: entry for entry in map(json.loads, lines)}


def ledger():
    """Latest cost per run id. A run counts at its worst case until its machine is confirmed deleted."""
    return {run: entry["usd"] for run, entry in entries().items()}


def reserved():
    """The part of the ledger that is only a worst case, because no delete was confirmed."""
    return {run: entry["usd"] for run, entry in entries().items() if entry["note"].endswith(RESERVED)}


def record(run, cost, note):
    RESULTS.mkdir(exist_ok=True)
    with (RESULTS / "ledger.jsonl").open("a") as f:
        f.write(json.dumps({"run": run, "usd": round(cost, 4), "note": note, "at": int(time.time())}) + "\n")


def approve(cost, limits=None):
    limits = limits or load("limits")
    for name in ("max_run_cost_usd", "max_total_cost_usd"):
        if limits.get(name) is None:
            raise Refused(f"No spending limit yet. Set {name} in config/limits.json.")
    if cost > limits["max_run_cost_usd"]:
        raise Refused(f"This run could cost ${cost:.2f}, above the ${limits['max_run_cost_usd']:.2f} limit per run.")
    spent = sum(ledger().values())
    if spent + cost > limits["max_total_cost_usd"]:
        raise Refused(
            f"${spent:.2f} is already spent or reserved. Adding ${cost:.2f} would pass the "
            f"${limits['max_total_cost_usd']:.2f} overall limit."
        )
    return cost


def plan(configs, hours, limits=None):
    """Worst-case cost in USD of testing these configurations on one rented machine. Raises Refused if that cannot work."""
    limits = limits or load("limits")
    machine = configs[0]["machine"]
    if hours > limits["max_hours"]:
        raise Refused(f"{hours} hours is above max_hours ({limits['max_hours']}).")
    if len({(c["machine_name"], c["engine"]) for c in configs}) > 1:
        raise Refused("Configurations can share one rental only if they have the same machine and the same engine.")
    missing = [k for k in ("type", "location") if k in machine and machine[k] is None]
    if missing:
        raise Refused(
            f"config/machines.json has no {' or '.join(missing)} for this machine. "
            f"List the provider's values with: uv run bench catalog {machine['provider']}"
        )
    for c in configs:
        if c["model"]["engine"] != c["engine"]:
            raise Refused(f"{c['name']}: this model file is for {c['model']['engine']}, not {c['engine']}.")
        if machine["vram_gb"] < c["model"]["min_vram_gb"]:
            raise Refused(
                f"{c['name']}: the model needs {c['model']['min_vram_gb']} GB of GPU memory, "
                f"this machine has {machine['vram_gb']}."
            )
    return hourly_usd(machine, limits) * (hours + TEARDOWN_HOURS)


def disk_gb(configs):
    """Room for every model, plus 80 GB for the system and the engine."""
    return 80 + sum(c["model"]["disk_gb"] for c in configs)

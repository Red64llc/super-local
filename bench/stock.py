"""Which configurations can start now? Free: it only asks the providers what they have."""

import os

from . import guard, providers


def ask():
    """One dict per configuration: `free` is True, False, or None if the provider could not be asked. `text` explains it."""
    configs = [guard.configuration(p.stem) for p in sorted(guard.CONFIGS.glob("*.json"))]
    asked, answers = {}, []
    for config in configs:
        machine = config["machine"]
        cuda = guard.pick("engines", config["engine"])["min_cuda"]
        same = (config["machine_name"], cuda)
        if same not in asked:
            asked[same] = ask_provider(machine, cuda)
        free, text = asked[same]
        answers.append({"config": config["name"], "gpu": machine["gpu"], "free": free, "text": text})
    return answers


def ask_provider(machine, cuda):
    name = machine["provider"]
    if not all(os.environ.get(variable) for variable in providers.ALL[name].needs):
        return None, f"no {name} key in .env"
    try:
        return (runpod if name == "runpod" else scaleway)(machine, cuda)
    except (RuntimeError, OSError) as error:
        if name == "runpod" and "answered 403" in str(error):
            return None, "your Runpod key cannot see the stock. Edit it: Developer API, Read for Catalog"
        return None, f"could not ask {name}: {error}"


def runpod(machine, cuda):
    api, gpu = providers.Runpod(), machine["type"]
    if places := api.stock(gpu, cuda):
        order = sorted(places, key=lambda place: (not place.startswith("US-"), place))  # a run tries the US first
        return True, ", ".join(f"{place} ({places[place].lower()})" for place in order)
    # Nothing fits. Say which of our conditions is in the way.
    reasons = []
    if older := api.stock(gpu, None):
        reasons.append(f"free in {', '.join(older)}, but with a driver too old for this engine (CUDA {cuda} needed)")
    if api.stock(gpu, cuda, cloud="COMMUNITY"):
        reasons.append("free on partner-hosted machines, which we do not use")
    return False, "none free" + "".join(f"; {reason}" for reason in reasons)


def scaleway(machine, cuda):
    level = providers.Scaleway().stock(machine["location"], machine["type"])
    return level != "shortage", f"{machine['location']} ({level})"


def lines(answers):
    marks = {True: "yes", False: "no", None: "?"}
    width = max(len(a["config"]) for a in answers)
    gpus = max(len(a["gpu"]) for a in answers)
    return [f"{marks[a['free']]:3}  {a['config']:{width}}  {a['gpu']:{gpus}}  {a['text']}" for a in answers]

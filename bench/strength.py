"""How strong a model is, from public scores that others measured. We never test this ourselves.

config/strength.json holds the scores with their source, date and margin of error. `refresh` downloads them again. Both
sources allow reuse with credit (CC BY 4.0), so every page that shows a score names its source.
"""

import csv
import io
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import guard, providers

PAGE = 100  # rows in one answer, the most that Hugging Face gives


def save(data):
    """One line for each model and each score, so that a change is easy to read on GitHub."""
    text = json.dumps(data, indent=2, ensure_ascii=False)
    text = re.sub(r"\{\n\s+([^{}]+?)\n\s+\}", lambda m: "{" + re.sub(r"\n\s+", " ", m[1]) + "}", text)
    (guard.CONFIG / "strength.json").write_text(text + "\n", encoding="utf-8")


# ---- what the pages show ----


def share(score, other):
    """How often people would prefer the first model, as a share of votes where a tie counts as half.

    This is the usual reading of an Arena rating: 400 points more means 10 to 1."""
    return 1 / (1 + 10 ** ((other - score) / 400))


def of(data, model, cost=None):
    """What to show for a model in each domain. `cost` is its price a month at the number of replies in the file.

    The words come first: a raw score means nothing by itself, so it is only in "raw", for a model's own page."""
    out, against = {}, data["against"]
    for key, domain in data["domains"].items():
        found, other = data["scores"][key].get(model), data["scores"][key].get(against)
        shown = {"score": None, "high": None, "worth": None, "note": "", "raw": ""}
        shown["text"] = shown["price"] = "no score yet"
        if found:
            digits = 0 if domain["source"] == "arena" else 1
            low, score, high = (f"{found[k]:.{digits}f}" for k in ("low", "score", "high"))
            shown |= {"score": found["score"], "high": found["high"], "raw": f"{score}, between {low} and {high}"}
            shown |= {"text": score, "note": "higher is better", "price": "no votes to compare"}
            if model == against:
                shown["note"] = "the model we compare with"
            elif other and not domain["votes"]:
                shown["note"] = f"{against} has {other['score']:.{digits}f}"
            if other and domain["votes"]:
                liked = share(found["score"], other["score"]) * 100
                if model == against:
                    shown["text"] = "50 of 100 votes"  # against itself: a tie
                else:
                    shown["text"] = f"{liked:.0f} of 100 votes"
                    shown["note"] = f"{'a tie with' if round(liked) == 50 else 'against'} {against}"
                if cost is not None:
                    shown["worth"] = cost / liked
                    shown["price"] = f"${shown['worth']:,.{0 if shown['worth'] >= 10 else 1}f} per vote"
        out[key] = shown
    return out


def levels(data):
    """For each domain, the well-known models a reader can choose as the minimum, strongest first."""
    return {
        key: sorted(
            ([name, s["score"]] for name, s in scores.items() if data["models"][name].get("level")),
            key=lambda level: -level[1],
        )
        for key, scores in data["scores"].items()
    }


# ---- download the scores again ----


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "bench"})
    with urllib.request.urlopen(request, timeout=60, context=providers.TLS) as answer:
        return answer.read().decode()


def arena(source, table):
    """Every row of one table. An incomplete answer is an error, because a missing row would look like a missing score."""

    def page(offset):
        return json.loads(get(f"{source['data']}&config={table}&offset={offset}&length={PAGE}"))

    first = page(0)
    total = first["num_rows_total"]
    with ThreadPoolExecutor(4) as pool:
        pages = [first, *pool.map(page, range(PAGE, total, PAGE))]
    rows = [entry["row"] for p in pages for entry in p["rows"]]
    if len(rows) != total:
        raise RuntimeError(f"Arena sent {len(rows)} of {total} rows of {table}. Nothing was changed. Try again later.")
    return rows


def from_arena(rows, category, name):
    """The entry with the most votes. A model can be listed several times, once for each effort: "Name (High)"."""

    def first(row, *keys):
        return next(row[key] for key in keys if row.get(key) is not None)

    found = [r for r in rows if r["category"] == category and re.sub(r" \([^()]*\)$", "", r["model_name"]) == name]
    if not found:
        return None
    best = max(found, key=lambda r: first(r, "vote_count", "session_count"))
    return {
        "score": round(first(best, "rating", "index_score"), 1),
        "low": round(first(best, "rating_lower", "index_score_ci_lower"), 1),
        "high": round(first(best, "rating_upper", "index_score_ci_upper"), 1),
        "as": best["model_name"],
        "date": best["leaderboard_publish_date"],
    }


def from_epoch(rows, name, day):
    row = next((r for r in rows if name and (r["Display name"] or r["Model"]) == name), None)
    if not row:
        return None
    score = float(row["eci"])
    # GPT-5 is one of the two fixed points of this scale, so it has no margin.
    low, high = (float(row[key]) if row[key] else score for key in ("eci_ci_low", "eci_ci_high"))
    return {"score": round(score, 1), "low": round(low, 1), "high": round(high, 1), "as": name, "date": day}


def refresh(day):
    """Download every score, save them, and return what changed as lines. All or nothing: scores of two days don't mix."""
    data = guard.load("strength")
    epoch = list(csv.DictReader(io.StringIO(get(data["sources"]["epoch"]["data"]))))
    tables = {d["table"] for d in data["domains"].values() if d["source"] == "arena"}
    rows = {table: arena(data["sources"]["arena"], table) for table in sorted(tables)}
    new, changes = {}, []
    for key, domain in data["domains"].items():
        new[key] = {}
        for model, names in data["models"].items():
            if domain["source"] == "epoch":
                found = from_epoch(epoch, names["epoch"], day)
            else:
                found = from_arena(rows[domain["table"]], domain["category"], names["arena"])
            if found:
                new[key][model] = found
            before = data["scores"][key].get(model)
            old, now = (s["score"] if s else "no score" for s in (before, found))
            if old != now:
                changes.append(f"{domain['name']}, {model}: {old} -> {now}")
        if data["against"] in data["scores"][key] and data["against"] not in new[key]:
            raise RuntimeError(f"{domain['name']}: {data['against']} has no score any more. Nothing was changed.")
    save(data | {"scores": new})
    return changes

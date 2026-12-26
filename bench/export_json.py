"""Write the versioned JSON export that LLM Ranker's daily cron reads.

Output (inside the built site, so GitHub Pages serves it):
  site/data/super-local-export.json             stable URL, what llm-ranker fetches
  site/data/super-local-export-<shortsha>.json  immutable copy of the same document

Contract (schema_version 1), consumed by llm-ranker:
  schema_version, generated_at, commit_sha, source_repo, machines, runs, api_prices,
  scenarios, assumptions, sha256

Every figure is copied from config/ or results/. Nothing is estimated. Prices keep their
source and date. Euro prices are also given in USD with the rate and its source from
config/limits.json, the same conversion the published pages use.

Usage: uv run python bench/export_json.py [--site site] [--commit SHA]
The commit defaults to $GITHUB_SHA, then to "git rev-parse HEAD".
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from bench import guard
from bench.paths import CONFIGS, RESULTS, ROOT

# Same patterns as bench/publish.py PRIVATE. Copied so the export does not import the page
# builder (which needs rich). Keep the two lists identical.
PRIVATE = {
    "an IP address": r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])",
    "an email address": r"[\w.+-]+@[\w-]+\.\w+",
    "a folder of a person": r"/(?:Users|home)/\w+",
    "a key": r"PRIVATE KEY|\brpa_\w{8}|\bSCW[A-Z0-9]{17}\b|\bhf_\w{8}|\bsk-\w{8}|\bssh-(?:rsa|ed25519) ",
}

SCHEMA_VERSION = 1
SOURCE_REPO = "Red64llc/super-local"
PAGES_BASE = "https://red64llc.github.io/super-local/"
STABLE_NAME = "super-local-export.json"

WORKLOAD_FIELDS = (
    "users",
    "requests",
    "failed",
    "within_limits",
    "total_tokens_per_s",
    "requests_per_s",
    "input_tokens",
    "cached_tokens",
    "output_tokens",
    "first_token_s_p50",
    "first_token_s_p95",
    "latency_s_p50",
)
PRICE_FIELDS = (
    "usd_per_million_input",
    "usd_per_million_output",
    "usd_per_million_cached",
    "usd_per_million_cache_write",
)


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def commit_sha(given=None):
    sha = given or os.environ.get("GITHUB_SHA")
    if not sha:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SystemExit(f"commit sha is not 40 hex characters: {sha!r}")
    return sha


def commit_time(sha):
    """The commit time, so rebuilding the same commit gives the same document."""
    if epoch := os.environ.get("SOURCE_DATE_EPOCH"):
        stamp = datetime.fromtimestamp(int(epoch), UTC)
    else:
        done = subprocess.run(
            ["git", "show", "-s", "--format=%cI", sha],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        stamp = datetime.fromisoformat(done.stdout.strip()) if done.returncode == 0 else datetime.now(UTC)
    return stamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def number(value):
    if value in (None, ""):
        return None
    found = re.match(r"\s*([0-9]+(?:\.[0-9]+)?)", str(value))
    return float(found.group(1)) if found else None


def machines():
    out = []
    for key, m in sorted(guard.load("machines").items()):
        out.append(
            {
                "id": key,
                "provider": m["provider"],
                "gpu": m["gpu"],
                "type": m.get("type"),
                "vram_gb": m["vram_gb"],
                "price_per_hour": m["price_per_hour"],
                "currency": m["currency"],
                "location": m["location"],
                "price_source": m["price_source"],
                "price_date": m["price_date"],
            }
        )
    return out


def runs():
    models = guard.load("models")
    configs = {p.stem: load_json(p) for p in CONFIGS.glob("*.json")}
    loaded = []
    for path in sorted(RESULTS.glob("*.json")):
        text = path.read_text(encoding="utf-8")
        for what, pattern in PRIVATE.items():  # same refusal as the public pages
            if re.search(pattern, text):
                raise guard.Refused(f"{path.name} seems to hold {what}. Nothing was exported.")
        loaded.append((path.stem, json.loads(text)))
    newest = {}
    for slug, r in sorted(loaded, key=lambda item: item[1]["started"]):
        newest[r["config"]] = slug
    out = []
    for slug, r in loaded:
        cfg = configs.get(r["config"], {})
        model = models.get(cfg.get("model"), {})
        facts = r.get("facts", {})
        workloads = {}
        for name, steps in r.get("workloads", {}).items():
            workloads[name] = [{k: step.get(k) for k in WORKLOAD_FIELDS if k in step} for step in steps]
        out.append(
            {
                "id": slug,
                "date": r["date"],
                "run": r.get("run"),
                "config": r["config"],
                "machine_id": cfg.get("machine"),
                "model": model.get("name"),
                "model_id": cfg.get("model"),
                "quant": model.get("precision"),
                "engine": cfg.get("engine"),
                "engine_version": r.get("engine_version"),
                "location": r.get("location"),
                "gpu": facts.get("GPU"),
                "gpu_memory": facts.get("GPU memory"),
                "gpu_power_limit_w": number(facts.get("GPU power limit")),
                "context_tokens": r.get("context_tokens"),
                "run_cost_usd": r.get("run_cost_usd"),
                "newest_for_config": newest.get(r["config"]) == slug,
                "workloads": workloads,
                "page_url": f"{PAGES_BASE}{slug}/",
                "result_url": f"{PAGES_BASE}{slug}/result.json",
            }
        )
    return out


def api_prices():
    limits = guard.load("limits")
    rate = limits.get("eur_to_usd")
    out = []
    for p in guard.load("published")["prices"]:
        row = {"model": p["model"], "seller": p["seller"]}
        euro = any(k.startswith("eur_per_million") for k in p)
        for field in PRICE_FIELDS:
            if field in p:
                row[field] = p[field]
            elif euro and "eur_" + field.removeprefix("usd_") in p:
                row[field] = round(p["eur_" + field.removeprefix("usd_")] * rate, 6)
        if euro:
            for key, value in p.items():
                if key.startswith("eur_per_million"):
                    row[key] = value
            row["eur_to_usd"] = rate
            row["eur_to_usd_source"] = limits.get("eur_to_usd_source")
        row["listed_currency"] = "EUR" if euro else "USD"
        if "long_prompts" in p:
            row["long_prompts"] = p["long_prompts"]
        row["source"] = p["source"]
        row["read_on"] = p["read_on"]
        for key in ("company", "servers"):
            if key in p:
                row[key] = p[key]
        out.append(row)
    return out


def scenarios():
    out = []
    for key, s in guard.load("scenarios")["scenarios"].items():
        out.append(
            {
                "id": key,
                "title": s["title"],
                "period": s["period"],
                "unit": s.get("unit"),
                "domain": s.get("domain"),
                "inputs": {
                    name: {k: v for k, v in spec.items() if k in ("label", "value", "min", "max", "percent")}
                    for name, spec in s.get("inputs", {}).items()
                },
                "jobs": [
                    {
                        "name": j["name"],
                        "times": j.get("times", []),
                        "tokens": j["tokens"],
                    }
                    for j in s.get("jobs", [])
                ],
                "page_url": f"{PAGES_BASE}{key}/",
            }
        )
    return out


def canonical(document):
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build_export(commit=None):
    sha = commit_sha(commit)
    limits = guard.load("limits")
    document = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": commit_time(sha),
        "commit_sha": sha,
        "source_repo": SOURCE_REPO,
        "machines": machines(),
        "runs": runs(),
        "api_prices": api_prices(),
        "scenarios": scenarios(),
        "assumptions": {
            "hours_per_month": 730,
            "staff_time_included": False,
            "eur_to_usd": limits.get("eur_to_usd"),
            "eur_to_usd_source": limits.get("eur_to_usd_source"),
        },
    }
    document["sha256"] = hashlib.sha256(canonical(document).encode("utf-8")).hexdigest()
    return document


def validate(document):
    """Fail the build rather than publish an export llm-ranker would reject."""
    if document["schema_version"] != SCHEMA_VERSION:
        raise SystemExit("schema_version mismatch")
    for key in ("machines", "runs", "api_prices", "scenarios"):
        if not isinstance(document[key], list) or not document[key]:
            raise SystemExit(f"{key} is missing or empty")
    body = {k: v for k, v in document.items() if k != "sha256"}
    if hashlib.sha256(canonical(body).encode("utf-8")).hexdigest() != document["sha256"]:
        raise SystemExit("sha256 does not match")
    text = json.dumps(document)
    for what, pattern in PRIVATE.items():
        if re.search(pattern, text):
            raise SystemExit(f"export seems to hold {what}")
    if len(text.encode("utf-8")) > 5 * 1024 * 1024:
        raise SystemExit("export is larger than 5 MiB")


def write(site, document):
    folder = Path(site) / "data"
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    stable = folder / STABLE_NAME
    stable.write_text(text, encoding="utf-8")
    (folder / f"super-local-export-{document['commit_sha'][:7]}.json").write_text(text, encoding="utf-8")
    return stable


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", default=str(ROOT / "site"))
    parser.add_argument("--commit")
    args = parser.parse_args(argv)
    document = build_export(args.commit)
    validate(document)
    print(write(args.site, document))


if __name__ == "__main__":
    main()

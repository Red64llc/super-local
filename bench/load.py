"""Response speed and load tests, run by EvalScope against any OpenAI-style chat endpoint."""

import base64
import contextlib
import itertools
import json
import os
import pickle
import random
import sqlite3
import statistics
import subprocess
import sys

from .engines import SERVED_NAME
from .paths import ROOT

# A step passes when enough requests meet both limits. MLPerf uses the same limits, but for 99% of requests.
FIRST_TOKEN_S = 3
PER_TOKEN_S = 0.08
SHARE = 0.95
# Nobody waits for each step of an agent, so those tests go on for as long as more users get at least this much more done.
GAIN = 1.1

WORDS = [
    "server",
    "model",
    "memory",
    "network",
    "report",
    "budget",
    "system",
    "review",
    "process",
    "quality",
    "supply",
    "contract",
    "design",
    "market",
    "energy",
    "record",
    "policy",
    "method",
    "result",
    "service",
    "schedule",
    "customer",
    "engine",
    "storage",
    "signal",
    "factory",
    "library",
]
TASK = (
    "Using the text above only as loose inspiration, write a detailed essay of at least 1500 words about running "
    "a small company, with a focus on {}. Do not stop early."
)


def text(seed, words):
    """Text that differs from the first word, so no server can answer from its prompt cache."""
    rng = random.Random(seed)
    out, count = [f"Document {rng.getrandbits(48):x}."], 0
    while count < words:
        n = rng.randint(8, 16)
        out.append(" ".join(rng.choice(WORDS) for _ in range(n)).capitalize() + ".")
        count += n
    return " ".join(out)


def question(seed, words):
    return f"{text(seed, words)}\n\n{TASK.format(random.Random(seed).choice(WORDS))}"


def chats(workload, seed, requests):
    """The messages of each request, after one more for warming up."""
    kind, words = workload["kind"], workload["input_words"]
    if kind == "new":  # nothing repeats
        return [[user(question(f"{seed}-{i}", words))] for i in range(requests + 1)]
    if kind == "questions":  # one document, a new question each time. The warm-up reads the document first
        document = text(seed, words)
        return [
            [user(f"{document}\n\nQuestion {i}. {TASK.format(WORDS[i % len(WORDS)])}")] for i in range(requests + 1)
        ]
    if (
        kind == "conversation"
    ):  # one chat that grows, like a coding session. The earlier replies are fixed, so all servers get the same
        messages, out = [], []
        for i in range(requests + 1):
            messages = [*messages, user(question(f"{seed}-{i}", workload["turn_words"] if i else words))]
            out.append(messages)
            messages = [*messages, {"role": "assistant", "content": text(f"{seed}-{i}-reply", workload["turn_words"])}]
        return out
    if kind == "jobs":  # one per agent, each a chat that grows. EvalScope puts the server's own replies in between
        steps, out = workload["steps"], []
        for job in range(requests // steps):
            words = [workload["input_words"], *spread(steps - 1, workload["turn_words"], 0.5, f"{seed}-{job}")]
            out.append([user(question(f"{seed}-{job}-{i}", n)) for i, n in enumerate(words)])
        return [[user(question(f"{seed}-warmup", 50))], *out]
    raise ValueError(f"Unknown kind of workload: {kind}")


def user(content):
    return {"role": "user", "content": content}


def lengths(requests):
    """Reply lengths from 300 to 700 tokens, 500 on average, the same for every server.

    With equal lengths, all users would finish and start again at the same moment, over and over.
    """
    return spread(requests, 500, 0.4, requests)


def spread(count, middle, share, seed):
    """Whole numbers evenly spread around the middle, up to this share above and below it, in a mixed order."""
    out = [round(middle * (1 - share + 2 * share * (i + 0.5) / count)) for i in range(count)]
    random.Random(seed).shuffle(out)
    return out


def good(test, level):
    """Whether a step went well. People wait for a reply, so its speed counts. Agents don't, so only failures count."""
    return not level["failed"] if test == "agents" else level["within_limits"] >= SHARE


def goes_on(workload, levels):
    """Whether to test the next number of users, after these steps."""
    last = levels[-1]
    if workload.get("until") != "no gain":
        return last["within_limits"] >= SHARE
    return not last["failed"] and (len(levels) == 1 or last["requests_per_s"] >= GAIN * levels[-2]["requests_per_s"])


def run(url, key, request, workload, out, seed, timeout):
    """Yield one result per number of users, and stop when more users make no sense."""
    out.mkdir(parents=True)
    levels = []
    for users, requests in zip(workload["users"], workload["requests"], strict=True):
        warmup, *measured = chats(workload, f"{seed}-{users}", requests)
        # A separate test: EvalScope's own warm-up takes a user slot and lowers the measured throughput.
        level(url, key, request, [warmup], [16], out / f"users-{users}-warmup", timeout, 1)
        limits = workload["reply_tokens"] if workload["kind"] == "jobs" else lengths(requests)
        levels.append(level(url, key, request, measured, limits, out / f"users-{users}", timeout, users))
        yield levels[-1]
        if not goes_on(workload, levels):
            return


def level(url, key, request, conversations, max_tokens, folder, timeout, users):
    """One step. With a list of reply lengths, each conversation is one request. With one length for all, each is a job:
    its messages are sent one after the other, each with everything before it.
    """
    folder.mkdir()
    prompts = folder / "prompts.jsonl"
    if isinstance(max_tokens, list):
        lines = [
            {"messages": messages, "max_tokens": limit, **request}
            for messages, limit in zip(conversations, max_tokens, strict=True)
        ]
        kind = {"dataset": "line_by_line"}
    else:  # EvalScope starts a new turn where it finds a reply, and sends the real reply instead of this one
        lines = [[m for step in job for m in (step, {"role": "assistant", "content": ""})] for job in conversations]
        kind = {"dataset": "custom_multi_turn", "multi_turn": True, "max_tokens": max_tokens, "extra_args": request}
        kind["db_commit_interval"] = 1  # its progress file counts jobs only, so `bench go` counts the saved steps
    prompts.write_text("".join(json.dumps(line) + "\n" for line in lines))
    settings = {
        "model": SERVED_NAME,
        "url": url,
        "api": "openai",
        "stream": True,
        **kind,
        "dataset_path": str(prompts),
        "number": len(conversations),
        "parallel": users,
        "outputs_dir": str(folder),
        "no_timestamp": True,
        "no_test_connection": True,
        "enable_progress_tracker": True,  # writes progress.json, which `bench go` shows
        "total_timeout": 600,
    }
    with (folder / "log.txt").open("w") as log:
        subprocess.run(
            [sys.executable, "-m", "bench.perf"],
            input=json.dumps(settings),
            text=True,
            cwd=ROOT,
            env={**os.environ, "BENCH_API_KEY": key},
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=timeout(),
            check=True,
        )
    return read(folder, users)


def steps_done(folder):
    """How many steps of the running jobs are finished."""
    with contextlib.closing(sqlite3.connect(f"{(folder / 'benchmark_data.db').as_uri()}?mode=ro", uri=True)) as db:
        return db.execute("SELECT count(*) FROM result").fetchone()[0]


def read(folder, users):
    path = next(folder.rglob("benchmark_summary.json"))
    summary = json.loads(path.read_text())
    with contextlib.closing(sqlite3.connect(path.parent / "benchmark_data.db")) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT * FROM result ORDER BY start_time").fetchall()
    # All users start at once, which only happens in a test. Judge what follows, and count failures everywhere.
    judged = rows[users if users > 1 else 0 :]
    good = [r for r in rows if r["success"]]
    timed = [r for r in judged if r["success"]]
    # Engines may leave the count out of a reply when nothing was reused, so one count shows that this engine reports it.
    reports_cache = any(r["cached_tokens"] is not None for r in good)
    answers = [a for a in map(first_answer_s, timed) if a is not None]
    return {
        "users": users,
        "requests": len(rows),
        "failed": len(rows) - len(good),
        "judged": len(judged),
        "within_limits": sum(within_limits(r) for r in judged) / len(judged),
        "first_token_s_p50": percentile([r["first_chunk_latency"] for r in timed], 50),
        "first_token_s_p95": percentile([r["first_chunk_latency"] for r in timed], 95),
        "first_answer_s_p50": percentile(answers, 50),
        "without_answer": len(timed) - len(answers),
        "per_token_s_p50": percentile([r["time_per_output_token"] for r in timed], 50),
        "per_token_s_p95": percentile([r["time_per_output_token"] for r in timed], 95),
        "latency_s_p50": percentile([r["latency"] for r in timed], 50),
        "total_tokens_per_s": summary["Output Throughput (tok/s)"],
        "requests_per_s": summary["Req Throughput (req/s)"],
        "input_tokens": mean([r["prompt_tokens"] for r in good]),
        "cached_tokens": mean([r["cached_tokens"] or 0 for r in good]) if reports_cache else None,
        "peak_input_tokens": max((r["prompt_tokens"] for r in good), default=None),
        "output_tokens": mean([r["completion_tokens"] for r in good]),
    }


def within_limits(row):
    return bool(
        row["success"]
        and row["first_chunk_latency"] <= FIRST_TOKEN_S
        and (row["time_per_output_token"] or 0) <= PER_TOKEN_S
    )


def first_answer_s(row):
    """Seconds until the first word of the answer itself, after any reasoning. None if the reply ended before that."""
    # EvalScope wrote this file itself a moment ago, so unpacking it is safe.
    messages = pickle.loads(base64.b64decode(row["response_messages"]))
    times = itertools.accumulate([row["first_chunk_latency"], *json.loads(row["inter_token_latencies"])])
    for message in messages:
        for choice in message.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                return next(times)
            if delta.get("reasoning_content") or delta.get("reasoning"):
                next(times)
    return None


def percentile(values, q):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    return statistics.quantiles(values, n=100, method="inclusive")[q - 1] if len(values) > 1 else values[0]


def mean(values):
    return statistics.fmean(values) if values else None

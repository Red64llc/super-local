"""Everything `bench go` does before a run: update the repository, choose, check, and ask. All of it is free."""

import os
import shutil
import subprocess
import sys
import time

from rich import box
from rich.panel import Panel
from rich.prompt import Confirm, IntPrompt
from rich.table import Table
from rich.text import Text

from . import guard, linux, providers, stock
from .game import COLORS, DIM, title
from .paths import ROOT
from .stack import unfinished

GOOD, WARN, BAD = COLORS["model"], COLORS["linux"], "#FF6B6B"


def prepare(console, args):
    """Returns whether to start the run. Fills in args.configs if none was given."""
    if not sys.stdin.isatty():
        raise guard.Refused("bench go asks questions, so it needs a terminal. In a script, use: uv run bench run NAME")
    console.print(title(console))
    if not args.no_update:
        with console.status("Looking for updates"):
            state, text = update()
        line(console, state, "Repository", text)
        if state == "updated":
            restart()
    if not args.configs:
        args.configs = [choose(console, args.hours)]
    configs = [guard.configuration(name) for name in args.configs]
    cost = guard.approve(guard.plan(configs, args.hours))
    if not preflight(console, configs):
        console.print(f"\n[{BAD}]Not ready yet.[/] Nothing was rented. Fix the lines marked ✗ and start again.\n")
        return False
    return confirm(console, configs, args.hours, cost)


def line(console, state, name, text):
    mark, color = {"good": ("✓", GOOD), "updated": ("↑", GOOD), "warn": ("!", WARN), "bad": ("✗", BAD)}[state]
    row = Table.grid(padding=(0, 1))
    row.add_column(width=3, justify="right")
    row.add_column(width=15)
    row.add_column()
    row.add_row(Text(mark, f"bold {color}"), Text(name, "bold"), Text(text, "" if state == "bad" else "dim"))
    console.print(row)


# ---- update ----


def git(*arguments):
    return subprocess.run(
        ["git", "-C", str(ROOT), *arguments],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


def update():
    """Move to the newest version only if that is a plain step forward. Git itself refuses to touch changed files.

    Returns (state, text), where state is "good", "updated" or "warn". A failed update never stops a run.
    """
    if unfinished():  # a run in another window reads these files until its machine is deleted
        return "warn", "not updated, because an earlier run is not confirmed deleted"
    try:
        upstream = git("rev-parse", "--abbrev-ref", "@{upstream}")
        if upstream.returncode:
            return "warn", "not updated: this copy does not follow a branch on GitHub"
        fetched = git("fetch", "--quiet")
        if fetched.returncode:
            return "warn", f"not updated: {last_line(fetched.stderr) or 'git fetch failed'}"
        ahead, behind = map(int, git("rev-list", "--left-right", "--count", "HEAD...@{upstream}").stdout.split())
        if not behind:
            return "good", "up to date" + (f", with {ahead} commits of your own" if ahead else "")
        if ahead:
            return "warn", f"not updated: you have {ahead} commits of your own, and GitHub has {behind} others"
        merged = git("merge", "--ff-only", "--no-autostash", "--quiet", "@{upstream}")
        if merged.returncode:
            files = ", ".join(x.strip() for x in merged.stderr.splitlines() if x.startswith("\t"))
            why = f"the update would overwrite your changes in {files}" if files else last_line(merged.stderr)
            return "warn", f"not updated: {why}"
        return "updated", f"updated with {behind} new commit{'s' if behind > 1 else ''}"
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return "warn", f"not updated: {error}"


def last_line(text):
    return (text.strip().splitlines() or [""])[-1]


def restart():
    """Run the new version, with the packages it asks for, instead of the old one that is already in memory."""
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        raise guard.Refused("The repository is updated. Please start the same command again.")
    sys.stdout.flush()
    os.chdir(ROOT)
    os.execv(uv, [uv, "run", "bench", *sys.argv[1:]])


# ---- choose ----


def choose(console, hours):
    with console.status("Asking the providers which GPUs are free"):
        answers = {a["config"]: a["free"] for a in stock.ask()}
    done = {p.stem.rpartition("-")[0] for p in guard.RESULTS.glob("*-*.json")}
    options = []
    for name in answers:
        config = guard.configuration(name)
        try:
            options.append((guard.plan([config], hours), config))
        except guard.Refused:
            options.append((None, config))
    options.sort(key=lambda o: (o[0] is None, o[0], o[1]["name"]))
    table = Table(box=box.SIMPLE_HEAD, header_style=DIM, pad_edge=False)
    for heading in ("", "Configuration", "GPU", "Free now", "At most", "Tested"):
        table.add_column(heading, justify="right" if heading in ("", "At most") else "left", no_wrap=True)
    free = {True: Text("yes", GOOD), False: Text("no", BAD), None: Text("unknown", "dim")}
    for i, (cost, config) in enumerate(options, 1):
        name = config["name"]
        price = f"${cost:.2f}" if cost is not None else "not ready"
        table.add_row(
            Text(str(i), f"bold {COLORS['server']}"),
            Text(name, "bold" if cost is not None else "dim"),
            config["machine"]["gpu"],
            free[answers[name]],
            price,
            Text("✓", GOOD) if name in done else "",
        )
    console.print(table)
    number = IntPrompt.ask(
        "Which one", console=console, choices=[str(i) for i in range(1, len(options) + 1)], show_choices=False
    )
    return options[number - 1][1]["name"]


# ---- check ----


def preflight(console, configs):
    """Show every check, so that all problems can be fixed at once. Returns whether the run can start."""
    machine, engine = configs[0]["machine"], guard.pick("engines", configs[0]["engine"])
    provider = machine["provider"]
    ready = True
    checks = [*providers.checks(provider, engine["image"]), ("Leftovers", lambda: leftovers(provider))]
    if provider == "scaleway":
        checks.append(("Linux image", lambda: linux.imported() and "copied to your account"))
    for name, check in checks:
        try:
            with console.status(f"Checking: {name}"):
                text = check()
            line(console, "good", name, text)
        except (guard.Refused, RuntimeError, OSError, subprocess.SubprocessError) as error:
            line(console, "bad", name, str(error))
            ready = False
    with console.status("Checking: free GPU"):
        free, text = stock.ask_provider(machine, engine["min_cuda"])
    # Advice, not a reason to stop: a machine can come free at any moment.
    line(console, "good" if free else "warn", f"Free {machine['gpu']}", text)
    return ready


def leftovers(provider):
    """Another machine would be paid for at the same time, and would not be noticed behind this run."""
    if left := unfinished():
        runs = ", ".join(stack.info["run"] for stack in left)
        raise guard.Refused(
            f"run {runs} is not confirmed deleted. If it is not running in another window: uv run bench down"
        )
    if not all(os.environ.get(variable) for variable in providers.ALL[provider].needs):
        raise guard.Refused("cannot be checked without a key")
    if found := providers.ALL[provider]().list():
        names = ", ".join(name for _, _, name in found)
        raise guard.Refused(f"{provider} still lists {names}. See uv run bench check")
    return "no machine of ours is running"


# ---- ask ----


def confirm(console, configs, hours, cost):
    machine, limits = configs[0]["machine"], guard.load("limits")
    spent = sum(guard.ledger().values())
    text = Text()
    text.append(f"{', '.join(c['name'] for c in configs)}\n", "bold")
    text.append(f"{machine['gpu']} at {machine['provider'].capitalize()}, for at most {hours:g} h")
    text.append(f" (until {time.strftime('%H:%M', time.localtime(time.time() + hours * 3600))})\n\n")
    text.append(f"${cost:.2f}", f"bold {WARN}")
    text.append(" at worst, usually less. The machine is deleted at the end, also after Ctrl+C.\n")
    label = "Spent or held back" if guard.reserved() else "Spent"
    text.append(f"{label} so far: ${spent:.2f} of your ${limits['max_total_cost_usd']:.2f} limit.", DIM)
    console.print()
    console.print(Panel(text, title="Insert coin", border_style=WARN, padding=(1, 2), width=min(80, console.width)))
    if Confirm.ask("Rent the machine and start", console=console, default=False):
        return True
    console.print("Nothing was rented.")
    return False

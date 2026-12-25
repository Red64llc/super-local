"""Benchmark self-hosted models on rented GPU machines. Run `uv run bench --help`."""

import argparse
import json
import os
import signal
import subprocess
import sys
import time

from dotenv import load_dotenv

from . import guard, linux, load, providers, report, stock
from .paths import RESULTS, ROOT, RUNS
from .stack import Leftover, NoneFree, Stack, no_interrupts, sweep


def stop(signum, frame):
    raise KeyboardInterrupt


def cmd_plan(args):
    configs = [guard.configuration(name) for name in args.configs]
    machine = configs[0]["machine"]
    cost = guard.plan(configs, args.hours)
    print(f"Worst case ${cost:.2f} for {args.hours} h (price from {machine['price_date']}: {machine['price_source']}).")
    guard.approve(cost)
    print("Within the spending limits.")


def cmd_run(args):
    workloads = {name: guard.pick("workloads", name) for name in args.workloads}
    config = guard.configuration(args.configs[0])
    providers.preflight(config["machine"]["provider"], guard.pick("engines", config["engine"])["image"])
    stack = Stack.create(args.configs, args.hours, args.ssh_from)
    print(
        f"Run {stack.info['run']}: worst case ${guard.ledger()[stack.info['run']]:.2f}, stops by "
        f"{time.strftime('%H:%M', time.localtime(stack.info['deadline']))}.",
        flush=True,
    )
    if sys.platform == "darwin":  # a Mac left alone goes to sleep, which cuts the connection
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    failure, results = None, []
    try:
        stack.up()
        print(f"Machine ready after {stack.info['machine_ready_s']} s.", flush=True)
        for name in args.configs:
            try:
                test(stack, name, workloads, results)
            except (RuntimeError, subprocess.SubprocessError) as error:  # the next configuration can still be tested
                print(f"{name} failed: {error}", flush=True)
                failure = error
    except (Exception, KeyboardInterrupt) as error:
        failure = error
        # Now, not after the delete: that can take minutes, and fail with an error of its own.
        print(f"The run stopped: {str(error) or type(error).__name__}", flush=True)
    finally:
        with no_interrupts():
            none = isinstance(failure, NoneFree)
            print("Checking that nothing is left." if none else "Deleting the machine.", flush=True)
            cost = stack.down()
            print(f"Deleted, and the provider lists nothing left. Estimated cost ${cost:.2f}.", flush=True)
            save(stack, results, cost)
    code = exit_code(failure) if failure else 0
    if code is None:
        raise failure
    return code  # the reason for a failure is on the screen already


def exit_code(error):
    """None for an error we did not expect, which is a bug and should show where it happened."""
    if isinstance(error, guard.Refused):
        return 2
    if isinstance(error, KeyboardInterrupt):
        return 130
    return 1 if isinstance(error, (RuntimeError, OSError, subprocess.SubprocessError)) else None


def test(stack, name, workloads, results):
    """Serve one configuration and measure it. Finished measurements stay in results, even if a later one fails."""
    config = guard.configuration(name)
    folder = stack.dir / name

    def measure(workload_name, label):
        print(f"Testing {label}", flush=True)
        levels = result["workloads"][label] = []
        request, workload = config["model"]["request"], workloads[workload_name]
        for level in load.run(
            stack.url(), stack.info["key"], request, workload, folder / label, stack.info["run"], stack.left
        ):
            levels.append(level)

    print(f"Starting {name}", flush=True)
    try:
        seconds = stack.serve(config)
        result = {"config": name, "model_start_s": seconds, "round_trip_ms": stack.round_trip_ms(), "workloads": {}}
        results.append(result)
        print(f"Model answering after {seconds} s.", flush=True)
        for workload_name in workloads:
            if workload_name != "router":
                measure(workload_name, workload_name)
        if config.get("router") and "router" in workloads:
            compare_router(stack, measure, folder)
    finally:
        stack.stop("model", folder / "model.log")


def compare_router(stack, measure, folder):
    """The same requests to the same running engine, first directly and then through the router."""
    measure("router", "without-router")
    try:
        stack.start_router()
        measure("router", "with-router")
    finally:
        stack.stop("router", folder / "router.log")


def save(stack, results, cost):
    RESULTS.mkdir(exist_ok=True)
    info = stack.info
    for result in results:
        engine = guard.pick("engines", guard.configuration(result["config"])["engine"])
        (RESULTS / f"{result['config']}-{info['run']}.json").write_text(
            json.dumps(
                {
                    "date": time.strftime("%Y-%m-%d"),
                    "started": info["started"],
                    "run": info["run"],
                    "run_cost_usd": cost,
                    "location": info.get("location"),
                    "engine_version": engine["version"],
                    "machine_ready_s": info["machine_ready_s"],
                    "facts": info["facts"],
                    **result,
                },
                indent=1,
            )
            + "\n"
        )
    if results:
        print(f"Report: {report.build()}")


def cmd_down(args):
    """Delete every machine started from here that is not confirmed deleted."""
    worst = None
    for path in sorted(RUNS.glob("*/run.json")):
        stack = Stack(path.parent.name)
        if "cost_usd" in stack.info:
            continue
        try:
            with no_interrupts():
                print(f"{stack.info['run']}: deleted. Estimated cost ${stack.down():.2f}.")
        except Leftover as error:
            worst = error
    if worst:
        raise worst
    print("Every run started from here is deleted.")


def cmd_check(args):
    """Exit with an error if any benchmark resource exists. With --delete-expired, remove those past their time limit.

    Without provider names, providers that have no key in .env are skipped."""
    found = failed = False
    skipped = []
    for name in args.providers or providers.ALL:
        needs = providers.ALL[name].needs
        if not args.providers and not all(os.environ.get(v) for v in needs):
            print(f"{name}: skipped, no key in .env")
            skipped.append(name)
            continue
        if args.delete_expired:
            try:
                sweep(name, lambda n: (providers.expiry(n) or 1e12) < time.time())
            except Leftover as error:
                print(error)
                failed = True
        try:
            left = providers.ALL[name]().list()
        except (RuntimeError, OSError) as error:
            print(f"{name}: could not check: {error}")
            failed = True
            continue
        for kind, _, resource in left:
            minutes = ((providers.expiry(resource) or 0) - time.time()) / 60
            print(f"{name}: {kind} {resource} ({minutes:.0f} minutes left)")
        found |= bool(left)
        if not left:
            print(f"{name}: nothing running")
    if len(skipped) == len(providers.ALL):
        raise guard.Refused("There is no provider key to check with. Put one in a file named .env, see .env.example.")
    return 1 if failed or (found and not args.delete_expired) else 0


def cmd_stock(args):
    """Exit with an error if no configuration can start."""
    answers = stock.ask()
    print("Can it start now?")
    print("\n".join(stock.lines(answers)))
    return 0 if any(a["free"] for a in answers) else 1


def cmd_image(args):
    if args.delete:
        linux.delete()
        print("Deleted from your Scaleway account.")
    else:
        print("Copying our Linux image from GitHub to your Scaleway account. This can take many minutes.", flush=True)
        linux.copy()
        print("Copied. Scaleway charges for storing it, until you run: uv run bench image --delete")


def cmd_catalog(args):
    for line in providers.ALL[args.provider]().catalog():
        print(line)


def cmd_report(args):
    print(report.build())


def main():
    p = argparse.ArgumentParser(prog="bench", description=__doc__)
    sub = p.add_subparsers(required=True)

    def add(name, function, help):
        c = sub.add_parser(name, help=help)
        c.set_defaults(function=function)
        return c

    names = list(guard.load("workloads"))
    for name, function, help in (
        ("plan", cmd_plan, "show the worst-case cost, start nothing"),
        ("run", cmd_run, "PAID: rent, serve, test, then delete"),
    ):
        c = add(name, function, help)
        c.add_argument(
            "configs",
            nargs="+",
            metavar="config",
            help="a file name in configs/, without .json. Several can share one rental if machine and engine are the same",
        )
        c.add_argument("--hours", type=float, default=1, help="hard time limit, default 1")
        if name == "run":
            c.add_argument("--ssh-from", help="Scaleway: the only address allowed to connect, yours by default")
            c.add_argument("--workloads", nargs="+", default=names)
    add("down", cmd_down, "delete the machines of interrupted runs")
    c = add("check", cmd_check, "ask the providers whether anything is still running")
    c.add_argument("providers", nargs="*", help="default: every provider you have a key for")
    c.add_argument("--delete-expired", action="store_true")
    add("stock", cmd_stock, "ask the providers which configurations can start now")
    c = add("image", cmd_image, "copy our hardened Linux image into your Scaleway account, needed once")
    c.add_argument("--delete", action="store_true", help="delete that copy")
    c = add("catalog", cmd_catalog, "list a provider's machine types and prices")
    c.add_argument("provider", choices=["scaleway"])
    add("report", cmd_report, "rebuild the comparison report")

    args = p.parse_args()
    load_dotenv(ROOT / ".env")
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    try:
        return args.function(args)
    except guard.Refused as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 2
    except Leftover as error:
        print(
            f"\nWARNING: SOMETHING MAY STILL BE BILLING. {error}\nDelete it in the provider's console now.",
            file=sys.stderr,
        )
        return 3
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return 130
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        print(f"Failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

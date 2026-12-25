"""`bench go`: it never overwrites the user's work, never rents without a yes, and always deletes."""

import contextlib
import io
import json
import os
import pty
import select
import sqlite3
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler
from types import SimpleNamespace

import pytest
from rich.console import Console

from bench import game, go, guard, providers, stack, stock
from bench.paths import ROOT

CONFIG = "us-3090-qwen3.8-llamacpp-4bit"
WITH_ROUTER = "us-l40s-qwen3.8-vllm-8bit"


# ---- update ----


@pytest.fixture
def copies(tmp_path, monkeypatch):
    """A repository "on GitHub", someone else's copy to change it from, and the user's copy, which is the one updated."""
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "t")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    hub, other, mine = tmp_path / "hub", tmp_path / "other", tmp_path / "mine"

    def git(folder, *arguments):
        done = subprocess.run(["git", "-C", folder, *arguments], check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def commit(folder, name, text):
        (folder / name).write_text(text)
        git(folder, "add", ".")
        git(folder, "commit", "-qm", text)

    hub.mkdir()
    git(hub, "init", "-q", "--bare", "-b", "main")
    git(tmp_path, "clone", "-q", hub, other)
    commit(other, "code", "one")
    commit(other, "ledger", "one")
    git(other, "push", "-q", "origin", "HEAD:main")
    git(tmp_path, "clone", "-q", hub, mine)
    monkeypatch.setattr(go, "ROOT", mine)

    def publish(name):
        commit(other, name, "two")
        git(other, "push", "-q", "origin", "HEAD:main")

    return SimpleNamespace(git=git, commit=commit, publish=publish, mine=mine)


def test_update_takes_new_commits_and_keeps_changed_files(copies):
    assert go.update() == ("good", "up to date")
    copies.publish("code")
    (copies.mine / "ledger").write_text("my spending")
    assert go.update() == ("updated", "updated with 1 new commit")
    assert (copies.mine / "code").read_text() == "two"
    assert (copies.mine / "ledger").read_text() == "my spending"


def test_update_never_overwrites_a_changed_file(copies):
    copies.publish("code")
    copies.git(copies.mine, "config", "merge.autostash", "true")
    (copies.mine / "code").write_text("mine")
    state, text = go.update()
    assert state == "warn"
    assert "overwrite your changes in code" in text
    assert (copies.mine / "code").read_text() == "mine"
    assert copies.git(copies.mine, "stash", "list") == ""


def test_update_leaves_own_commits_alone(copies):
    copies.publish("code")
    copies.commit(copies.mine, "new", "mine")
    before = copies.git(copies.mine, "rev-parse", "HEAD")
    assert go.update()[0] == "warn"
    assert copies.git(copies.mine, "rev-parse", "HEAD") == before


def test_update_waits_while_a_run_uses_the_files(copies, limits, monkeypatch):
    monkeypatch.setenv("RUNPOD_API_KEY", "k")
    stack.Stack.create([CONFIG], 1, None)
    copies.publish("code")
    assert go.update() == ("warn", "not updated, because an earlier run is not confirmed deleted")
    assert (copies.mine / "code").read_text() == "one"


def test_a_failed_update_does_not_stop_a_run(copies):
    copies.git(copies.mine, "checkout", "-qb", "idea")
    assert go.update() == ("warn", "not updated: this copy does not follow a branch on GitHub")
    copies.git(copies.mine, "checkout", "-q", "main")
    copies.git(copies.mine, "remote", "set-url", "origin", "/nowhere")
    assert go.update()[0] == "warn"


# ---- check and ask ----


def console(**options):
    return Console(file=io.StringIO(), force_terminal=True, width=100, height=40, highlight=False, **options)


@pytest.fixture
def ready(monkeypatch):
    """A computer and a provider where every check passes."""
    monkeypatch.setenv("RUNPOD_API_KEY", "key-123")
    monkeypatch.setattr(providers.Runpod, "list", lambda self: [])
    monkeypatch.setattr(providers.shutil, "which", lambda program: program)
    monkeypatch.setattr(providers, "terraform_version", lambda: "1.12.0")
    monkeypatch.setattr(stock, "ask_provider", lambda machine, cuda: (True, "US-TX-3 (high)"))
    monkeypatch.setattr(go.sys, "stdin", SimpleNamespace(isatty=lambda: True))


def prepare(answer, monkeypatch, *configs):
    monkeypatch.setattr("builtins.input", lambda *a: answer.pop(0))
    show = console()
    args = SimpleNamespace(configs=list(configs), hours=1, no_update=True)
    return go.prepare(show, args), args.configs, show.file.getvalue()


def test_only_a_yes_starts_a_run(ready, limits, monkeypatch):
    for answer, starts in (("y", True), ("n", False), ("", False)):
        started, _, text = prepare([answer], monkeypatch, CONFIG)
        assert started is starts
        assert "$0.90" in text
        assert "key-123" not in text


def test_every_problem_is_shown_at_once_and_nothing_is_asked(ready, limits, monkeypatch):
    monkeypatch.setattr(providers, "terraform_version", lambda: "1.11.2")
    monkeypatch.delenv("RUNPOD_API_KEY")
    started, _, text = prepare([], monkeypatch, CONFIG)  # a question would fail: there is no answer left
    assert not started
    assert "Your Terraform is 1.11.2" in text
    assert "RUNPOD_API_KEY is not set" in text


def test_no_free_gpu_is_advice_only(ready, limits, monkeypatch):
    monkeypatch.setattr(stock, "ask_provider", lambda machine, cuda: (False, "none free"))
    started, _, text = prepare(["y"], monkeypatch, CONFIG)
    assert started
    assert "none free" in text


def test_a_machine_left_behind_stops_a_new_run(ready, limits, monkeypatch):
    monkeypatch.setattr(providers.Runpod, "list", lambda self: [("pod", "1", "superlocal-9999999999-bb")])
    started, _, text = prepare([], monkeypatch, CONFIG)
    assert not started
    assert "superlocal-9999999999-bb" in text


def test_choosing_from_the_list(ready, limits, monkeypatch):
    names = sorted(p.stem for p in guard.CONFIGS.glob("*.json"))
    monkeypatch.setattr(stock, "ask", lambda: [{"config": n, "free": None} for n in names])
    started, [chosen], text = prepare(["1", "y"], monkeypatch)
    assert started
    assert chosen.startswith("us-3090")  # the cheapest come first
    assert all(n in text for n in names)


def test_without_a_terminal_it_points_to_run(limits, bench, monkeypatch, capsys):
    monkeypatch.setattr(go.sys, "stdin", io.StringIO())
    assert bench("go", CONFIG) == 2
    assert "uv run bench run" in capsys.readouterr().err


# ---- the picture ----


def level(users, speed=100, good=1.0, requests=20):
    return {"users": users, "requests": requests, "failed": 0, "within_limits": good, "first_token_s_p50": 0.4,
            "total_tokens_per_s": speed, "requests_per_s": 0.1, "latency_s_p50": 13.0, "output_tokens": 460.0,
            "peak_input_tokens": 26000}  # fmt: skip


@pytest.fixture
def play(monkeypatch):
    """Returns a function that starts a game for a configuration, with a clock that only moves when told."""
    monkeypatch.setattr(guard, "ledger", lambda: {"r": 0.9})
    monkeypatch.setattr(game.time, "sleep", lambda s: None)
    workloads = guard.load("workloads")

    def start(name, **options):
        clock = SimpleNamespace(now=1000.0)
        show = game.Game(console(**({"color_system": "truecolor"} | options)), clock=lambda: clock.now)
        info = {"run": "r", "started": 1000.0, "deadline": 4600.0, "usd_per_hour": 0.6}
        with show.running(SimpleNamespace(info=info), [name], workloads):
            pass
        return show, clock

    return start


def picture(show):
    text = Console(file=io.StringIO(), width=100)
    text.print(show.picture())
    return text.file.getvalue()


def test_layers_light_up_only_when_they_run(play):
    show, _ = play(CONFIG)
    assert "■" not in picture(show)
    assert "Runpod's, not ours" in picture(show)
    assert "not in this test" in picture(show)  # the router
    show.layer("server")
    show.layer("engine")
    assert picture(show).count("■") == 2
    show.layer("model")
    show.layer("model", up=False)
    assert picture(show).count("■") == 1  # the engine and the model are one program


def test_a_configuration_with_a_router(play):
    show, _ = play(WITH_ROUTER)
    assert "LiteLLM" in picture(show)
    assert show.tests == 8  # six, and the router test with and without it


def test_progress_is_what_the_load_test_wrote(play, tmp_path):
    show, clock = play(CONFIG)
    show.testing("chat", guard.load("workloads")["chat"], tmp_path)
    assert "warming up" in picture(show)
    folder = tmp_path / "users-1" / "bench"
    folder.mkdir(parents=True)
    (folder / "progress.json").write_text(json.dumps({"processed_count": 7}))
    assert "7/20 replies" in picture(show)
    clock.now += 50
    assert "no new reply for 50 s" in picture(show)
    show.measured(level(1))
    assert "no new reply" not in picture(show)
    assert "2 users at once" in picture(show)
    show.measured(level(2, good=0.5))  # too slow, so the test ends here
    assert show.users() == 0
    assert "slow" in picture(show)


def test_the_picture_has_room_for_everything(play, tmp_path):
    """In a window of 80 by 24, the smallest usual one, at every moment and with the longest texts."""
    show, clock = play(WITH_ROUTER, legacy_windows=False)
    show.console = Console(file=io.StringIO(), force_terminal=True, color_system="truecolor", width=80, height=24)
    workloads = guard.load("workloads")
    workloads["agents"].pop("until")  # so that it goes through all its steps here

    def look():
        for _ in range(12):
            clock.now += 0.17
            lines = show.console.render_lines(show, pad=False)
            assert len(lines) <= 23
            assert "no picture" not in "".join(s.text for line in lines for s in line)

    look()
    for name in ("server", "engine", "model", "router"):
        show.layer(name)
        show.tail("loading [bold] " * 30)
        look()
    for name, label in (
        ("document-again", "document-again"),
        ("agents", "agents"),
        ("chat", "chat"),
        ("router", "without-router"),
    ):
        show.testing(label, workloads[name], tmp_path)
        for users in workloads[name]["users"]:
            look()
            show.measured(level(users, speed=12345))
    look()
    show.deleting("Deleting the machine.")
    look()
    show.deleted(0.04)
    look()
    show.summary()


def test_a_broken_picture_does_not_disturb_the_run(play, monkeypatch):
    show, _ = play(CONFIG)
    monkeypatch.setattr(show, "picture", lambda: 1 / 0)
    show.note("Deleting")
    assert "Deleting" in show.__rich__().plain


def test_log_lines_never_show_our_key(limits, monkeypatch):
    monkeypatch.setenv("RUNPOD_API_KEY", "k")
    run = stack.Stack.create([CONFIG], 1, None)
    monkeypatch.setattr(run, "ssh", lambda command, **options: f"start\rapi_key={run.info['key']} 40%\n\n")
    assert run.last_words("model") == "api_key=<key> 40%"
    monkeypatch.setattr(run, "ssh", lambda command, **options: (run.info["key"] + "x" * 380)[-400:])
    assert run.info["key"][-10:] not in run.last_words("model")


# ---- stopping ----


@pytest.mark.parametrize("way", ["ctrl-c", "closed window"])
def test_the_machine_is_deleted_when_the_user_leaves(serve_http, tmp_path, way):
    class Api(BaseHTTPRequestHandler):
        pods, deleted = {}, False

        def log_message(self, *args):
            pass

        def reply(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            pods = [{"id": i, "name": n} for i, n in Api.pods.items()]
            self.reply({"pods": pods, "pagination": {"hasNextPage": False, "nextCursor": None}})

        def do_POST(self):
            Api.pods["1"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.reply({})

        def do_DELETE(self):
            Api.pods.clear()
            Api.deleted = True
            self.reply({})

    window, inside = pty.openpty()
    subprocess.run(["stty", "cols", "100", "rows", "40"], stdin=inside, check=True)
    process = subprocess.Popen(
        [sys.executable, "-m", "tests.window", "go", CONFIG, "--no-update"],
        cwd=ROOT, stdin=inside, stdout=inside, stderr=inside, start_new_session=True,
        env={**os.environ, "TEST_FOLDER": str(tmp_path), "RUNPOD_API_BASE_URL": serve_http(Api),
             "RUNPOD_API_KEY": "key-123", "TERM": "xterm-256color", "PYTHONWARNINGS": "ignore"},
    )  # fmt: skip
    os.close(inside)
    shown = b""
    try:

        def read_until(word):
            nonlocal shown
            until = time.time() + 40
            while word not in shown:
                assert select.select([window], [], [], until - time.time())[0], shown[-2000:]
                shown += os.read(window, 65536)

        read_until(b"[y/n]")
        os.write(window, b"y\n")
        read_until(b"RENTED")
        assert Api.pods
        if way == "ctrl-c":
            os.write(window, b"\x03")
            read_until(b"Estimated cost")
        else:
            os.close(window)
        # Deleting asks once more after 15 seconds whether it worked.
        assert process.wait(60) == (130 if way == "ctrl-c" else process.returncode)
    finally:
        process.kill()
    assert Api.deleted
    assert Api.pods == {}
    [last] = {json.loads(x)["run"]: json.loads(x) for x in (tmp_path / "results/ledger.jsonl").open()}.values()
    assert "deleted" in last["note"]
    assert b"key-123" not in shown


def test_steps_of_running_jobs_are_counted_as_they_finish(play, tmp_path):
    show, _ = play(CONFIG)
    show.testing("agents", guard.load("workloads")["agents"], tmp_path)
    folder = tmp_path / "users-1" / "bench"
    folder.mkdir(parents=True)
    (folder / "progress.json").write_text(json.dumps({"processed_count": 0}))
    with contextlib.closing(sqlite3.connect(folder / "benchmark_data.db")) as db:
        db.execute("CREATE TABLE result (success INTEGER)")
        db.executemany("INSERT INTO result VALUES (?)", [(1,)] * 3)
        db.commit()
    assert "3/8 replies" in picture(show)


@pytest.mark.parametrize(
    ("options", "hours", "tests"),
    [
        ((), 1, set()),
        (("--agents",), 1.5, {"agents", "documents"}),
        (("--agents", "--hours", "2"), 2, {"agents", "documents"}),
    ],
)
def test_the_tests_for_agents_run_only_when_asked_for(bench, monkeypatch, options, hours, tests):
    seen = []
    monkeypatch.setattr("bench.__main__.cmd_run", seen.append)
    bench("run", CONFIG, *options)
    assert seen[0].hours == hours
    assert set(seen[0].workloads) == {"document", "document-again", "coding", "chat", "router"} | tests


def test_agents_are_judged_by_failures_and_not_by_the_first_word(play, tmp_path):
    show, _ = play(CONFIG)
    show.testing("agents", guard.load("workloads")["agents"], tmp_path)
    show.measured(level(1, good=0.2))
    assert "slow" not in picture(show)
    show.measured(level(2, good=0.2) | {"failed": 4})
    assert "fail" in picture(show)
    show.console, show.cost = Console(file=io.StringIO(), width=200), 0.9
    show.summary()
    text = " ".join(show.console.file.getvalue().split())
    assert "4 of 20" in text
    assert (
        "1 agent at once worked without a failure, and finished 360 steps an hour. With 2, 4 of 20 steps failed."
        in text
    )
    assert "shared by all agents" in text  # two texts of 26,000 tokens in the 32,768 of this setup
    assert "20% of replies" not in text

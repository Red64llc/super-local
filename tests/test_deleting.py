"""The part that protects the user's money: whatever happens, the machine is deleted, and never wrongly reported as deleted."""

import json
import subprocess
from http.server import BaseHTTPRequestHandler
from typing import ClassVar

import pytest

from bench import guard, providers, stack

CONFIG = "us-l40s-qwen3.8-vllm-8bit"
EXPIRED, RUNNING = "superlocal-1000000000-aa", "superlocal-9999999999-bb"


@pytest.fixture
def runpod(monkeypatch, serve_http):
    class Api(BaseHTTPRequestHandler):
        pods, refuse_deletes, broken = {}, 0, False

        def log_message(self, *args):
            pass

        def reply(self, code, body=None):
            data = json.dumps(body).encode() if body is not None else b""
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if Api.broken:
                return self.reply(500, {})
            pods = [{"id": i, "name": n} for i, n in Api.pods.items()]
            return self.reply(200, {"pods": pods, "pagination": {"hasNextPage": False, "nextCursor": None}})

        def do_DELETE(self):
            if Api.refuse_deletes:
                Api.refuse_deletes -= 1
                return self.reply(429, {})
            Api.pods.pop(self.path.split("/")[-1], None)
            return self.reply(204)

    monkeypatch.setenv("RUNPOD_API_BASE_URL", serve_http(Api))
    monkeypatch.setenv("RUNPOD_API_KEY", "k")
    monkeypatch.setattr(stack.time, "sleep", lambda s: None)
    return Api


def test_sweep_deletes_only_matching_and_retries(runpod):
    runpod.pods = {"1": EXPIRED, "2": RUNNING, "3": "someone-elses"}
    runpod.refuse_deletes = 2
    stack.sweep("runpod", lambda name: name.startswith(EXPIRED))
    assert set(runpod.pods) == {"2", "3"}


def test_sweep_never_reports_success_when_it_cannot_check(runpod):
    runpod.broken = True
    with pytest.raises(stack.Leftover, match="could not check"):
        stack.sweep("runpod", lambda name: True, tries=2)


def test_check_deletes_only_expired(runpod, bench):
    runpod.pods = {"1": EXPIRED, "2": RUNNING, "3": "superlocal-manual"}
    assert bench("check", "runpod", "--delete-expired") == 0
    assert set(runpod.pods) == {"2", "3"}


def test_check_fails_while_something_runs(runpod, bench):
    assert bench("check", "runpod") == 0
    runpod.pods = {"2": RUNNING}
    assert bench("check", "runpod") == 1
    runpod.broken = True
    assert bench("check", "runpod") == 1


@pytest.mark.parametrize("error", [RuntimeError("boom"), KeyboardInterrupt(), TimeoutError("over")])
def test_machine_is_deleted_when_a_run_fails(runpod, limits, bench, monkeypatch, error):
    def fail(self):
        runpod.pods["9"] = self.info["name"]
        raise error

    monkeypatch.setattr(stack.Stack, "up", fail)
    assert bench("run", CONFIG) != 0
    assert runpod.pods == {}
    assert sum(guard.ledger().values()) < 0.01  # the reservation was replaced by the real, tiny cost


def test_a_machine_that_cannot_be_deleted_is_reported_loudly(runpod, limits, bench, monkeypatch, capsys):
    monkeypatch.setattr(stack.Stack, "up", lambda self: runpod.pods.update({"9": self.info["name"]}))
    runpod.refuse_deletes = 1000
    assert bench("run", CONFIG) == 3
    assert "MAY STILL BE BILLING" in capsys.readouterr().err
    assert sum(guard.ledger().values()) > 1  # still counted at its worst case


def test_down_deletes_an_interrupted_run_once(runpod, limits, bench):
    killed = stack.Stack.create([CONFIG], 1, None)
    runpod.pods = {"1": killed.info["name"], "2": RUNNING}
    assert bench("down") == 0
    assert set(runpod.pods) == {"2"}
    spent = guard.ledger()
    assert bench("down") == 0
    assert guard.ledger() == spent


def test_keys_are_removed_after_deleting(runpod, limits, bench):
    killed = stack.Stack.create([CONFIG], 1, None)
    assert killed.key.stat().st_mode & 0o077 == 0
    assert (killed.dir / "vars.json").stat().st_mode & 0o077 == 0
    bench("down")
    assert not killed.key.exists()
    assert not (killed.dir / "vars.json").exists()


@pytest.mark.parametrize("answer", [{}, {"stopAt": "x", "restarts": {"policy": "NEVER"}}])
def test_a_time_limit_the_provider_ignores_is_an_error(monkeypatch, answer):
    monkeypatch.setenv("RUNPOD_API_KEY", "k")
    monkeypatch.setattr(providers, "call", lambda *args: answer)
    with pytest.raises(RuntimeError, match="did not accept the time limit"):
        providers.Runpod().limit("p1", 2_000_000_000)


def test_scaleway_machine_deletes_itself(monkeypatch, tmp_path):
    """Runs the real script, with a systemd-run that only shows its arguments and a home folder that is not /root."""
    monkeypatch.setenv("SCW_SECRET_KEY", "scw-secret")
    script = providers.Scaleway().limit_script("fr-par-2/abc", 4200)
    fake = tmp_path / "systemd-run"
    fake.write_text('#!/bin/sh\necho "$@"\n')
    fake.chmod(0o755)
    done = subprocess.run(
        ["bash", "-s"], input=script.replace("/root", str(tmp_path)), text=True, capture_output=True, check=True,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
    )  # fmt: skip
    assert "--on-active=4200" in done.stdout
    assert "scw-secret" not in done.stdout
    settings = tmp_path / "time-limit"
    assert settings.stat().st_mode & 0o077 == 0
    assert 'data = "{\\"action\\": \\"terminate\\"}"' in settings.read_text()
    assert "/zones/fr-par-2/servers/abc/action" in settings.read_text()


def test_run_is_refused_before_anything_starts(limits, bench, monkeypatch, capsys):
    monkeypatch.delenv("RUNPOD_API_KEY", raising=False)
    assert bench("run", CONFIG) == 2
    assert "RUNPOD_API_KEY is not set" in capsys.readouterr().err
    assert bench("run", CONFIG, "--hours", "5") == 2
    assert guard.ledger() == {}


@pytest.fixture
def scaleway(monkeypatch, serve_http):
    class Api(BaseHTTPRequestHandler):
        """One of each thing that costs money, plus one of each that belongs to someone else."""

        zone = "/zones/fr-par-2"
        found: ClassVar = {
            f"/instance/v1{zone}/servers": [{"id": "s1", "name": EXPIRED}, {"id": "s2", "name": "other"}],
            f"/instance/v1{zone}/volumes": [{"id": "v1", "name": EXPIRED}, {"id": "v2", "name": "other"}],
            f"/block/v1{zone}/volumes": [{"id": "b1", "name": EXPIRED}, {"id": "b2", "name": "other"}],
            f"/instance/v1{zone}/ips": [{"id": "i1", "tags": [EXPIRED]}, {"id": "i2", "tags": []}],
        }

        def log_message(self, *args):
            pass

        def reply(self, code, body=None):
            data = json.dumps(body).encode() if body is not None else b""
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in Api.found:
                return self.reply(200, {path.split("/")[-1]: Api.found[path]})
            return self.reply(200, {"server": {"state": "running"}})

        def do_POST(self):
            assert json.loads(self.rfile.read(int(self.headers["Content-Length"]))) == {"action": "terminate"}
            self.remove(self.path.removesuffix("/action"))

        def do_DELETE(self):
            self.remove(self.path)

        def remove(self, path):
            kind, item = path.rsplit("/", 1)
            Api.found[kind] = [x for x in Api.found[kind] if x["id"] != item]
            self.reply(204)

    monkeypatch.setenv("SCW_API_URL", serve_http(Api))
    for variable in providers.Scaleway.needs:
        monkeypatch.setenv(variable, "k")
    monkeypatch.setattr(stack.time, "sleep", lambda s: None)
    return Api


def test_scaleway_sweep_deletes_the_machine_its_disks_and_its_address(scaleway):
    stack.sweep("scaleway", lambda name: name == EXPIRED)
    assert [[x["id"] for x in items] for items in scaleway.found.values()] == [["s2"], ["v2"], ["b2"], ["i2"]]

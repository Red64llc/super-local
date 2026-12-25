"""A whole run against stand-ins: a fake provider and Terraform, but a real container, real SSH and real load tests."""

import json
import os
import platform
import shutil
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import ClassVar

import pytest

from bench import guard, stack
from bench.paths import ROOT

pytestmark = pytest.mark.skipif(
    not shutil.which("docker") or subprocess.run(["docker", "info"], capture_output=True).returncode != 0,
    reason="needs Docker",
)
IMAGE = POD = "super-local-test-pod"
LLAMA_8, LLAMA_4 = "us-l40s-qwen3.8-llamacpp-8bit", "us-l40s-qwen3.8-llamacpp-4bit"


def docker(*args, check=True):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check)


class Api(BaseHTTPRequestHandler):
    """Runpod's API for the one container that the fake Terraform starts."""

    limit: ClassVar = {}

    def log_message(self, *args):
        pass

    def reply(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        found = docker("container", "inspect", POD, check=False)
        pod = json.loads(found.stdout)[0] if found.returncode == 0 else None
        if self.path.endswith("/pods"):
            pods = [{"id": "p1", "name": pod["Config"]["Labels"]["name"]}] if pod else []
            return self.reply({"pods": pods, "pagination": {"hasNextPage": False, "nextCursor": None}})
        address = pod["NetworkSettings"]["Networks"]["bridge"]["IPAddress"]
        ssh = {"direct": {"host": address, "port": 22}}
        return self.reply({"id": "p1", "cost": 0.5, "dataCenterId": "US-TX-3", "ssh": ssh, **Api.limit})

    def do_PATCH(self):
        Api.limit = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.reply({})

    def do_DELETE(self):
        docker("rm", "-f", POD)
        self.reply({})


@pytest.fixture(scope="module")
def image():
    """Our real layer, as image/Dockerfile builds it, on a small stand-in for an engine's image."""
    if os.environ.get("TEST_POD_IS_BUILT") == "true":  # GitHub keeps it from an earlier run with the same files
        return
    network = ["--network=host", "--build-arg=HTTPS_PROXY"]
    if os.environ.get("SSL_CERT_FILE"):  # behind a company proxy with a certificate of its own
        network.append(f"--secret=id=ca,src={os.environ['SSL_CERT_FILE']}")
    docker("build", "-q", *network, "-t", "super-local-test-layer", str(ROOT / "image"))
    docker("build", "-q", *network, "-t", IMAGE, "-f", str(ROOT / "tests/pod/Dockerfile"), str(ROOT / "tests"))


@pytest.fixture
def pod(image, serve_http, limits, monkeypatch, tmp_path):
    docker("rm", "-f", POD, check=False)
    terraform = tmp_path / "bin" / "terraform"
    terraform.parent.mkdir()
    terraform.write_text(f"#!{sys.executable}\n" + (Path(__file__).parent / "pod" / "terraform.py").read_text())
    terraform.chmod(0o755)
    monkeypatch.setenv("PATH", str(terraform.parent), prepend=":")
    monkeypatch.setenv("RUNPOD_API_BASE_URL", serve_http(Api))
    monkeypatch.setenv("RUNPOD_API_KEY", "very-secret")
    few = {"kind": "new", "input_words": 50, "users": [1, 2], "requests": [2, 6]}
    small = {"chat": few, "router": few}
    known = guard.load
    monkeypatch.setattr(guard, "load", lambda name: small if name == "workloads" else known(name))
    yield
    docker("rm", "-f", POD, check=False)


def saved(results):
    return {r["config"]: r for r in (json.loads(p.read_text()) for p in results.glob("*.json"))}


def test_two_configurations_on_one_rental(pod, bench, results, tmp_path):
    assert bench("run", LLAMA_8, LLAMA_4, "--hours", "0.2") == 0
    assert Api.limit["restarts"] == {"policy": "NEVER", "terminateOnExit": True}
    assert docker("container", "inspect", POD, check=False).returncode != 0  # although Terraform left it
    found = saved(results)
    assert set(found) == {LLAMA_8, LLAMA_4}
    for name, result in found.items():
        assert [s["failed"] for s in result["workloads"]["chat"]] == [0, 0]
        assert result["location"] == "US-TX-3"
        assert result["facts"]["CPU"]
        assert result["facts"]["Linux kernel"] == platform.release()  # a container shows its machine's kernel
        [log] = (tmp_path / "runs").glob(f"*/{name}/model.log")
        text = log.read_text()
        assert guard.configuration(name)["model"]["source"] in text  # the server was really restarted
        assert "user 2000 in /models" in text  # not root
    assert LLAMA_4 in (results / "report.md").read_text()
    [terraform_log] = (tmp_path / "runs").glob("*/terraform.log")
    assert "very-secret" not in terraform_log.read_text()


def test_the_container_ends_itself_when_the_time_is_over(pod, tmp_path):
    """What deletes the machine if the computer that started it is gone: Runpod deletes a pod whose container ended."""
    start = (ROOT / "terraform/runpod/start.sh").read_text()
    settings = ["-e", "SSH_PUBLIC_KEY=x", "-e", "SSHD_CONFIG=", "-e", "TIME_LIMIT_S=3"]
    began = time.time()
    subprocess.run(["docker", "run", "--rm", "--name", POD, *settings, IMAGE, "bash", "-c", start], timeout=30)
    assert time.time() - began >= 3  # it ran until the limit, and then ended


def test_ollama(pod, bench, results):
    name = "us-3090-qwen3.8-ollama-4bit"
    assert bench("run", name, "--hours", "0.2") == 0
    assert [w for w, steps in saved(results)[name]["workloads"].items() if steps] == ["chat"]


def test_vllm_with_and_without_the_real_router(pod, bench, results):
    name = "us-l40s-qwen3.8-vllm-8bit"
    assert bench("run", name, "--hours", "0.2") == 0
    workloads = saved(results)[name]["workloads"]
    direct, routed = workloads["without-router"], workloads["with-router"]
    assert [s["failed"] for s in direct + routed] == [0, 0, 0, 0]
    assert [s["output_tokens"] for s in direct + routed] == [50, 50, 50, 50]
    assert all(s["first_answer_s_p50"] for s in routed)  # the router keeps reasoning and answer apart
    assert "What a router adds" in (results / "report.md").read_text()


def test_one_broken_configuration_does_not_stop_the_next(pod, bench, results, monkeypatch, capsys):
    known = guard.configuration

    def configuration(name):
        config = known(name)
        if name == LLAMA_8:
            config["args"] = ["--broken"]
        return config

    monkeypatch.setattr(guard, "configuration", configuration)
    assert bench("run", LLAMA_8, LLAMA_4, "--hours", "0.2") == 1
    assert "out of memory" in capsys.readouterr().out
    assert set(saved(results)) == {LLAMA_4}


def test_too_expensive_machine_is_deleted(pod, bench, results, monkeypatch, capsys):
    monkeypatch.setattr(guard, "hourly_usd", lambda machine, limits: 0.4)  # Runpod's stand-in charges 0.5
    assert bench("run", LLAMA_8, "--hours", "0.2") == 2
    assert "more than the $0.40/h planned" in capsys.readouterr().err
    assert docker("container", "inspect", POD, check=False).returncode != 0


def test_docker_commands_for_a_virtual_machine(pod, tmp_path):
    """The commands Scaleway's machine runs, on this computer. Only the graphics card is left out."""

    def run(action):
        command = stack.DOCKER[action].replace("{image}", IMAGE).replace("--gpus=all ", "")
        # Names that cannot clash with anything else on this computer
        command = command.replace("{name}", "super-local-test-model")
        root = [] if os.geteuid() == 0 else ["sudo"]  # as on the machine
        return subprocess.run([*root, "bash", "-c", command], cwd=tmp_path, capture_output=True, text=True)

    (tmp_path / "super-local-test-model.sh").write_text(
        "echo hello from the model, user $(id -u); touch works; ls /models; sleep 60"
    )
    try:
        assert run("start").returncode == 0
        assert run("alive").returncode == 0
        time.sleep(1)
        assert run("log").stdout.split("\n")[:2] == [
            "hello from the model, user 2000",
            "works",
        ]  # not root, and it can write
        assert run("stop").returncode == 0
        assert run("alive").returncode != 0
    finally:
        docker("rm", "-f", "super-local-test-model", check=False)

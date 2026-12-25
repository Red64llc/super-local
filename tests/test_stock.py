"""What happens when a provider has no free machine."""

import json

import pytest

from bench import providers, stack, stock

GPU, L40S = "NVIDIA GeForce RTX 3090", "NVIDIA L40S"
CONFIG = "us-3090-qwen3.8-llamacpp-4bit"
NONE_FREE = (
    "Error: Creating pod failed\n\n  with runpod_pod.bench,\n\nAPI returned status 400: "
    '{"detail":"There are no longer any instances\navailable with the requested specifications."}'
)


@pytest.fixture
def runpod(monkeypatch):
    """Runpod's answers, by whether the question names a driver version and by who owns the machines."""
    monkeypatch.setenv("RUNPOD_API_KEY", "k")
    answers = {}

    def call(method, url, headers, body=None):
        assert "include=AVAILABILITY" in url
        assert "product=POD" in url
        return {"gpus": answers.get("COMMUNITY" if "COMMUNITY" in url else "minCudaVersion" in url, [])}

    monkeypatch.setattr(providers, "call", call)
    return answers


def gpu(name, **places):
    found = [{"id": i.replace("_", "-"), "name": i, "availability": level} for i, level in places.items()]
    return {"id": name, "availability": "LOW", "dataCenters": found}


def answers():
    return {a["config"]: a for a in stock.ask()}


def test_free_machines_are_listed_with_the_us_first(runpod):
    runpod[True] = [gpu(GPU, EU_RO_1="HIGH", US_TX_3="LOW", US_KS_2="NONE")]
    found = answers()
    assert found[CONFIG]["free"] is True
    assert found[CONFIG]["text"] == "US-TX-3 (low), EU-RO-1 (high)"
    assert found["us-l40s-qwen3.8-vllm-8bit"]["free"] is False
    assert found["fr-l40s-qwen3.8-vllm-8bit"]["free"] is None  # no key


def test_what_is_in_the_way_is_named(runpod):
    runpod[False] = [gpu(GPU, EU_RO_1="LOW")]
    runpod["COMMUNITY"] = [{"id": GPU, "availability": "LOW"}]
    text = answers()[CONFIG]["text"]
    assert "EU-RO-1, but with a driver too old" in text
    assert "partner-hosted" in text


def test_a_key_without_the_permission_says_which_one(runpod, monkeypatch):
    def refuse(*args):
        raise RuntimeError("GET x answered 403: b''")

    monkeypatch.setattr(providers, "call", refuse)
    answer = answers()[CONFIG]
    assert answer["free"] is None
    assert "Read for Catalog" in answer["text"]


def test_the_command(runpod, bench, capsys):
    assert bench("stock") == 1
    runpod[True] = [gpu(GPU, US_TX_3="LOW")]
    assert bench("stock") == 0
    assert f"yes  {CONFIG}" in capsys.readouterr().out


@pytest.fixture
def full(monkeypatch, tmp_path, limits):
    """A Terraform that finds no machine, unless it may look anywhere and `elsewhere` exists."""
    program = tmp_path / "terraform"
    (tmp_path / "message").write_text(NONE_FREE)
    program.write_text(
        f'#!/bin/sh\ncase "$*" in *location=\\[\\]*) [ -e {tmp_path}/elsewhere ] && exit 0;; *apply*) ;; *) exit 0;; esac\n'
        f"cat {tmp_path}/message >&2\nexit 1\n"
    )
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    monkeypatch.setenv("RUNPOD_API_KEY", "k")
    monkeypatch.setattr(providers, "terraform_version", lambda: "1.12.0")
    empty = {"pods": [], "pagination": {"hasNextPage": False}}
    monkeypatch.setattr(providers, "call", lambda *args: empty)
    return tmp_path


def test_other_locations_are_tried_when_the_us_is_full(full, capsys):
    run = stack.Stack.create([CONFIG], 1, None)
    with pytest.raises(stack.NoneFree):
        run.apply()
    (full / "elsewhere").touch()
    run.apply()
    assert json.loads((run.dir / "vars.json").read_text())["location"][0].startswith("US-")


def test_none_free_is_said_once_and_in_one_line(full, bench, capsys):
    assert bench("run", CONFIG) == 1
    shown = capsys.readouterr()
    assert (shown.out + shown.err).count("Runpod has no free RTX 3090 that fits right now. Nothing was rented.") == 1
    assert "Creating pod" not in shown.out + shown.err
    assert "uv run bench stock" in shown.out
    assert "Deleting the machine" not in shown.out

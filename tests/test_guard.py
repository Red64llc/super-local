import subprocess

import pytest

from bench import guard
from bench.paths import ROOT
from tests.conftest import LIMITS

MODEL = {"engine": "vllm", "min_vram_gb": 24, "disk_gb": 20}
MACHINE = {"provider": "runpod", "type": "x", "vram_gb": 48, "price_per_hour": 1.0, "currency": "USD"}


def config(machine=None, model=None, **changes):
    return {
        "name": "c",
        "machine_name": "m",
        "engine": "vllm",
        "machine": MACHINE | (machine or {}),
        "model": MODEL | (model or {}),
        **changes,
    }


def test_nothing_paid_runs_without_a_limit():
    with pytest.raises(guard.Refused, match="No spending limit"):
        guard.approve(0.01, {"max_run_cost_usd": None, "max_total_cost_usd": None})


def test_worst_case_includes_storage_and_time_to_delete():
    assert guard.plan([config()], 1, LIMITS) == pytest.approx(1.10 * 1.5)


def test_worst_case_converts_euros():
    assert guard.plan([config({"currency": "EUR"})], 1, LIMITS) == pytest.approx(1.10 * 1.5 * 1.1)


def test_configurations_on_one_machine_cost_one_rental():
    assert guard.plan([config(), config()], 1, LIMITS) == guard.plan([config()], 1, LIMITS)


@pytest.mark.parametrize(
    ("configs", "hours", "reason"),
    [
        ([config()], 3, "max_hours"),
        ([config({"vram_gb": 16})], 1, "GPU memory"),
        ([config({"type": None})], 1, "no type"),
        ([config({"currency": "GBP"})], 1, "eur_to_usd"),
        ([config(model={"engine": "ollama"})], 1, "model file is for ollama"),
        ([config(), config(machine_name="other")], 1, "share one rental"),
        ([config(), config(engine="ollama")], 1, "share one rental"),
    ],
)
def test_plan_refuses(configs, hours, reason):
    with pytest.raises(guard.Refused, match=reason):
        guard.plan(configs, hours, LIMITS)


def test_limits_count_reserved_runs_until_deleted():
    guard.record("a", 4, "reserved")
    with pytest.raises(guard.Refused, match="per run"):
        guard.approve(6, LIMITS)
    with pytest.raises(guard.Refused, match="overall"):
        guard.approve(4.5, LIMITS)
    guard.record("a", 1, "deleted")
    guard.approve(4.5, LIMITS)


def test_unknown_names_are_refused():
    with pytest.raises(guard.Refused, match="Unknown configuration"):
        guard.configuration("nope")
    with pytest.raises(guard.Refused, match="Unknown machine"):
        guard.pick("machines", "nope")


@pytest.mark.parametrize("name", [p.stem for p in guard.CONFIGS.glob("*.json")])
def test_every_configuration_fits_its_machine_and_the_limits(name):
    config = guard.configuration(name)
    guard.pick("engines", config["engine"])
    assert guard.plan([config], 1) <= guard.load("limits")["max_run_cost_usd"]


def test_disk_grows_with_every_model():
    assert guard.disk_gb([config()]) == 100
    assert guard.disk_gb([config(model={"disk_gb": 120})]) == 200
    assert guard.disk_gb([config(model={"disk_gb": 40}), config(model={"disk_gb": 40})]) == 160


def test_nothing_private_is_in_the_repository():
    """An ignored file that was added anyway, such as the spending record, would replace everyone's own on `git pull`."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--ignored", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True
    )
    assert (listed.returncode, listed.stdout) == (0, "")

import subprocess

import pytest

from bench import engines, guard


@pytest.mark.parametrize("name", [p.stem for p in guard.CONFIGS.glob("*.json")])
def test_every_configuration_makes_a_valid_script(name):
    config = guard.configuration(name)
    script = engines.script(config, "secret")
    subprocess.run(["bash", "-n"], input=script, text=True, check=True)
    assert config["model"]["source"] in script
    assert "127.0.0.1" in script
    assert "0.0.0.0" not in script
    for argument in [*config["args"], *config["model"]["args"]]:
        assert (argument.replace("=", " ", 1) if config["engine"] == "llama.cpp" else argument) in script
    if config["engine"] != "ollama":  # which has no key of its own
        assert "API_KEY=secret" in script


def test_arguments_cannot_run_commands():
    config = {"engine": "vllm", "model": {"source": "a; touch /tmp/x", "args": []}, "args": ["$(id)"]}
    assert "'a; touch /tmp/x' '$(id)'" in engines.script(config, "k")


def test_router_script_is_valid_and_private():
    script = engines.router_script("secret")
    subprocess.run(["bash", "-n"], input=script, text=True, check=True)
    assert "--host 127.0.0.1" in script

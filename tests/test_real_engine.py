"""The real llama.cpp, without a GPU and with a small model. Run it with `uv run pytest -m real`."""

import json
import subprocess
import time
import urllib.request

import pytest

from bench import engines, guard

MODEL = "Qwen/Qwen2.5-0.5B-Instruct-GGUF:Q4_K_M"
CONTAINER = "super-local-real-engine"
NAMES = [p.stem for p in guard.CONFIGS.glob("*.json") if json.loads(p.read_text())["engine"] == "llama.cpp"]


def ask():
    body = {"model": engines.SERVED_NAME, "max_tokens": 5, "messages": [{"role": "user", "content": "Hello"}]}
    headers = {"Authorization": "Bearer secret", "Content-Type": "application/json"}
    url = f"http://127.0.0.1:{engines.PORT}/v1/chat/completions"
    with urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode(), headers), timeout=60) as reply:
        return json.load(reply)


@pytest.mark.real
@pytest.mark.parametrize("name", NAMES)
def test_llama_cpp_answers_with_the_settings_of_each_configuration(name):
    config = guard.configuration(name)
    config["model"] = config["model"] | {"source": MODEL}
    image = guard.pick("engines", "llama.cpp")["base"]
    run = ["docker", "run", "--detach", "--name", CONTAINER, "--network=host", "--volume=super-local-models:/root"]
    subprocess.run([*run, "--entrypoint=bash", image, "-c", engines.script(config, "secret")], check=True)
    try:
        deadline = time.time() + 240
        while True:
            try:
                assert ask()["usage"]["completion_tokens"] > 0
                return
            except OSError as error:
                state = ["docker", "inspect", "--format={{.State.Running}}", CONTAINER]
                running = subprocess.run(state, capture_output=True, text=True).stdout.strip() == "true"
                if not running or time.time() > deadline:
                    logs = subprocess.run(["docker", "logs", "--tail=40", CONTAINER], capture_output=True, text=True)
                    pytest.fail(f"{error}\n{logs.stdout}{logs.stderr}")
                time.sleep(2)
    finally:
        subprocess.run(["docker", "rm", "--force", CONTAINER], capture_output=True)

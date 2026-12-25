"""The command that serves a model, for each engine. The same script runs on a pod and inside Docker on a virtual machine.

Every engine listens on the machine itself only, on port 8000, and serves the model under one name.
"""

import json
import shlex

PORT = 8000
ROUTER_PORT = 4000
SERVED_NAME = "bench"


def script(config, key):
    """A bash script that serves the model of this configuration."""
    return "set -euo pipefail\n" + ENGINES[config["engine"]](
        config["model"], [*config["model"]["args"], *config["args"]], key
    )


def router_script(key):
    """A bash script that puts LiteLLM in front of the running engine, under the same model name and key.

    It has no database, so it does not keep usage records or budgets like a full installation would.
    """
    config = {
        "model_list": [
            {
                "model_name": SERVED_NAME,
                "litellm_params": {
                    "model": f"hosted_vllm/{SERVED_NAME}",
                    "api_base": f"http://127.0.0.1:{PORT}/v1",
                    "api_key": key,
                },
            }
        ],
        "general_settings": {"master_key": key},
    }
    return (
        "set -euo pipefail\numask 077\n"
        f"cat > /tmp/router.yaml <<'END'\n{json.dumps(config)}\nEND\n"
        "export LITELLM_LOCAL_MODEL_COST_MAP=True LITELLM_TELEMETRY=False\n"
        f"exec /opt/router/venv/bin/litellm --config /tmp/router.yaml --host 127.0.0.1 --port {ROUTER_PORT}\n"
    )


def vllm(model, args, key):
    return (
        f"export VLLM_API_KEY={key} VLLM_NO_USAGE_STATS=1\n"
        f"exec vllm serve {shlex.join([model['source'], *args])} --served-model-name={SERVED_NAME} "
        f"--enable-prompt-tokens-details --host=127.0.0.1 --port={PORT}\n"
    )


def llama_cpp(model, args, key):
    """The program refuses --name=value, and finds its own libraries only when it is started from their folder."""
    parts = [part for argument in args for part in argument.split("=", 1)]
    return (
        f"cd /app\nexport LLAMA_API_KEY={key} LD_LIBRARY_PATH=/app:${{LD_LIBRARY_PATH:-}}\n"
        f"exec /app/llama-server --hf-repo {shlex.quote(model['source'])} {shlex.join(parts)} --no-mmproj --no-ui "
        f"--alias {SERVED_NAME} --host 127.0.0.1 --port {PORT}\n"
    )


def ollama(model, args, key):
    """Ollama is set through environment variables and has no key of its own: only the SSH tunnel reaches it."""
    settings = shlex.join([f"OLLAMA_HOST=127.0.0.1:{PORT}", "OLLAMA_KEEP_ALIVE=-1", "OLLAMA_NO_CLOUD=1", *args])
    source = shlex.quote(model["source"])
    return (
        f"export {settings}\nollama serve &\nserver=$!\n"
        "until ollama list >/dev/null 2>&1; do kill -0 $server; sleep 1; done\n"
        f"ollama pull {source} 2>&1 | tail -c 500\nollama cp {source} {SERVED_NAME}\nwait $server\n"
    )


def context_tokens(config):
    """How much text the engine was started for. llama.cpp shares it among all users, the others give it to each."""
    names = ("--max-model-len", "--ctx-size", "OLLAMA_CONTEXT_LENGTH")
    settings = dict(a.split("=", 1) for a in [*config["model"]["args"], *config["args"]] if "=" in a)
    return next((int(settings[n]) for n in names if n in settings), None)


ENGINES = {"vllm": vllm, "llama.cpp": llama_cpp, "ollama": ollama}

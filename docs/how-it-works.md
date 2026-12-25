# How it works

**Status:** rehearsed against local stand-ins only. Nothing on this page has been proven on a real GPU or at a real provider.

## A run, step by step

1. **Check the limits.** The worst-case cost must fit the spending limits, or nothing starts.
2. **Rent the machine** with Terraform.
3. **Set a time limit on the machine**, so that it does not depend on your computer.
4. **Lock it down.** See [Security](#security).
5. **Serve the model and measure it**, through an SSH connection.
6. **Delete the machine**, also after an error or Ctrl-C, then ask the provider whether anything is left.
7. **Write the result** and the report to `results/`.

## Commands

| Command | What it does |
|---|---|
| `uv run bench plan NAME` | Free. Shows the worst-case cost |
| `uv run bench run NAME` | **Paid.** Rents, tests, deletes. The time limit is one hour; change it with `--hours 1.5` |
| `uv run bench check` | Free. Asks your providers whether anything is still running |
| `uv run bench down` | Deletes what an interrupted run left behind |
| `uv run bench report` | Rebuilds the report from the saved results |
| `uv run bench stock` | Free. Asks the providers which configurations can start now, and what is in the way of the others |
| `uv run bench catalog scaleway` | Free. Lists Scaleway's GPU machines, prices and images. Needs a key |

Several configurations can share one rental if they use the same machine and engine:

```sh
uv run bench run us-l40s-qwen3.8-llamacpp-8bit us-l40s-qwen3.8-llamacpp-4bit --hours 1.5
```

## Keys

Copy `.env.example` to `.env` and fill in the provider you use, or set the same names as environment variables. Git ignores
`.env`. Make a key only for this tool. At Scaleway, use a project of its own, and a key that can only manage Instances and
Block Storage in it: [a copy of that key is placed on the rented machine](#what-stops-a-surprise-bill).

## What stops a surprise bill

- **Spending limits.** `config/limits.json` caps one run at $9.50 and all runs together at $20. Change them to suit you.
- **A time limit on every run**, one hour unless you change it.
- **A check after deleting.** The tool asks the provider what still exists, removes leftovers, and warns if it cannot confirm.

If your computer crashes or loses its connection, the machine is meant to delete itself 10 minutes after the time limit:

| | How | What it does not cover |
|---|---|---|
| Runpod | Right after creation, Runpod is told to stop the pod at that time. The container also ends itself then, which deletes the pod | The seconds before this is set |
| Scaleway | As soon as SSH works, the machine gets a timer that deletes it through Scaleway's API. For this, a copy of your Scaleway key sits on the machine, readable by its administrator only | The first minutes, before this is set. The disk and IP address stay, and cost cents, until you run `uv run bench down` |

So after every run, and always after a crash, use `uv run bench check` and look at the provider's console. Costs shown by
the tool are estimates from list prices, not the provider's invoice.

## What is measured

[EvalScope](https://github.com/modelscope/evalscope) sends the requests. Settings are in `config/workloads.json`.

| Test | What it imitates |
|---|---|
| `chat` | Short questions from 1, 2, 4, 8, 16, 32 and 64 users at once. Every prompt is different, so no answer comes from a cache |
| `document` | One user asks about a long document, about 7,500 words |
| `document-again` | The same user asks more questions about the same document |
| `coding` | One chat that keeps growing, like a coding session |
| `router` | The same requests with and without a router (LiteLLM) in front, for configurations that ask for it |

- A step passes when 95% of requests get the first token within 3 seconds and at most 80 ms per token after that. The test
  stops at the first step that fails.
- The first request of each simultaneous user is not judged, because they all arrive at the same moment.
- The steps with 1 and 2 users send 20 and 40 requests, to save money. Their results are less certain.
- Reasoning is switched off, or set to low for gpt-oss, which cannot switch it off. With reasoning on, answers start later.
- Times include the network between you and the machine. The report shows the round trip separately.

The report follows [the criteria](criteria.md). It quotes a published quality score for each model, with its source and
date, because this project does not test quality.

## Security

- **Scaleway** (a virtual machine): SSH with keys only and from your address only, every other incoming port blocked,
  security updates on, and the result checked.
- **Runpod** (a container): SSH with keys only. The machine underneath belongs to Runpod and cannot be locked down from
  here, and SSH cannot be limited to one address.
- **Both:** the model server listens on the machine itself only, and you reach it through SSH. The disk is not encrypted
  with a key of yours, and the machine can reach the internet, because it has to download the model.

This is enough for a short test with made-up text. It is not a production setup, so don't send it real company data.

## Images

[`image/Dockerfile`](../image/Dockerfile) adds an SSH server and the router to the official vLLM, llama.cpp and Ollama
images. GitHub builds the result and stores it at `ghcr.io/red64llc/super-local`. The images hold no keys, models or
private data. The model is downloaded when a machine starts. Exact versions are in `config/engines.json`.

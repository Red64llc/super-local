# How it works

**Status:** two runs with llama.cpp have completed on a real L40S at Runpod. Everything else has only been rehearsed against
local stand-ins: Scaleway, the other engines and GPUs, and a machine that deletes itself after its time limit.

## A run, step by step

1. **Check the limits.** The worst-case cost must fit the spending limits, or nothing starts.
2. **Rent the machine** with Terraform.
3. **Set a time limit on the machine**, so that it does not depend on your computer.
4. **Check that it is locked down**, and on Scaleway admit your address only. See [Security](#security).
5. **Serve the model and measure it**, through an SSH connection.
6. **Delete the machine**, also after an error or Ctrl-C, then ask the provider whether anything is left.
7. **Write the result** and the report to `results/`.

## The layers

The [picture in the README](../README.md#the-layers-of-a-local-llm) shows seven layers.

super-local sets up layers 1 to 5 to benchmark them, and deletes the server afterwards. It can lock down Linux only on a
virtual machine, because a rented container runs on the provider's own system. The router is added only when a
configuration asks for it.

To run a stack every day, you also need layers 6 and 7: monitoring, and records that let you audit it for errors,
compliance and performance. super-local does not include them. The report it writes compares configurations, and is not an
audit of a running system.

## Commands

| Command | What it does |
|---|---|
| `uv run bench go` | Updates, checks, asks, and only then does the same as `run`, with a live picture. `NAME`, `--hours` and `--no-update` are optional |
| `uv run bench plan NAME` | Free. Shows the worst-case cost |
| `uv run bench run NAME` | **Paid.** Rents, tests, deletes. The time limit is one hour; change it with `--hours 1.5`. `--agents` adds [two longer tests](#agents-at-work) |
| `uv run bench check` | Free. Asks your providers whether anything is still running |
| `uv run bench down` | Deletes what an interrupted run left behind |
| `uv run bench report` | Rebuilds the report from the saved results |
| `uv run bench site` | Makes the conclusions, a page for each kind of work, one that compares every setup, and a page for each result, in `site/` on your computer, and opens it |
| `uv run bench scores` | Downloads the public strength scores again, into `config/strength.json` |
| `uv run bench publish` | Sends new results to GitHub, for [the public page](#the-public-page). Asks first |
| `uv run bench stock` | Free. Asks the providers which configurations can start now, and what is in the way of the others |
| `uv run bench catalog scaleway` | Free. Lists Scaleway's GPU machines and prices. Needs a key |
| `uv run bench image` | Copies [our Linux image](#the-linux-image) into your Scaleway account, needed once. Storing it costs cents a month, until `uv run bench image --delete` |

Several configurations can share one rental if they use the same machine and engine:

```sh
uv run bench run us-l40s-qwen3.8-llamacpp-8bit us-l40s-qwen3.8-llamacpp-4bit --hours 1.5
```

### The picture of `bench go`

A layer lands when that part of the stack has really started. The crowd is as large as the number of simulated users, and
the finished replies, speeds and time are the real ones. The cost is an estimate. Speech bubbles are decoration. If no
reply arrives for 45 seconds, it says so. A layer that super-local does not set up, such as Linux on Runpod, stays dark.

It needs a window of at least 80 by 23 characters and 256 colors. In a smaller one it leaves out the drawing and keeps the
numbers. Ctrl+C, or closing the window, deletes the machine.

During the load test, each small person is one simulated user:

<p align="center">
  <img src="images/bench-go-64-users.png" width="600" alt="The load test with 64 simulated users. On the left, 64 small people send messages to a smiling stack of layers. On the right are the layers that are running, the number of users and finished replies, and the speed of the tests so far. Below are the time, the cost so far and the highest possible cost."><br>
  <sub>From a rehearsal with stand-ins, so the speeds and costs are not results.</sub>
</p>

### The public page

`uv run bench site` turns every file in `results/` into a page you can play with, on your own computer. Nothing is sent.
Every number comes from the result, or is calculated from it as in the report. In the crowd, the unhappy people stand for
the share of requests over our limits. The text in "Feel the speed" is ours, but its timing is measured.
The explanations behind each "i" are in `bench/web/words.json`.

The first page starts with the conclusions: for each kind of work, whether to stay with a service or rent a GPU, and both
prices. Each one opens a page with the reasons, where the numbers can be changed. The kinds of work are in
[`config/scenarios.json`](../config/scenarios.json): a new one needs no code. `conclusion` in `bench/web/plan.js` holds the
rule for "Stay", "Not proven yet" and "Rent".

Below that, the first page shows the cost of 1,000 agent steps beside the tasks that users confirmed for each model, and from how
many steps a month a rented server costs less (`bench/costs.py`). The prices are in [`config/published.json`](../config/published.json).

A second page compares every setup. You can filter and sort, and the address keeps your choices, so a link shows others the
same view. A filter appears only when the setups differ in it.

A third page lists the open models that come close to frontier models. The rule, licenses and servers are in
[`config/open-models.json`](../config/open-models.json), and the scores in `config/strength.json`.

`uv run bench publish` then commits the new result files, and nothing else, and pushes them to `main`. It shows what it
will send and asks first. It refuses a file that seems to hold a key, an IP or email address, or a personal folder.

GitHub builds the same pages from the results on `main` and puts them online. This stays off until an owner of the
repository opens Settings, Pages, and chooses **GitHub Actions** as the source. The first time, also start the workflow
**Public page** by hand on the Actions tab. A page is public even if its repository is private.

A page uses today's prices and settings from `config/`, also for an older result.

## Keys

Your keys stay on your computer, in a file named `.env` that Git ignores, or in environment variables. Nothing in this
repository asks you to store a key on GitHub. [How to make a key](setup.md) at Runpod or Scaleway.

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
| `agents` | 1, 2, 4, 8 and 16 agents at once. Only with `--agents` |
| `documents` | 2, 4 and 8 people at once, each asking about long documents of their own. Only with `--agents` |

- A step passes when 95% of requests get the first token within 3 seconds and at most 80 ms per token after that. The test
  stops at the first step that fails.
- The first request of each simultaneous user is not judged, because they all arrive at the same moment.
- The steps with 1 and 2 users send 20 and 40 requests, to save money. Their results are less certain.
- Reasoning is switched off, or set to low for gpt-oss, which cannot switch it off. With reasoning on, answers start later.
- Times include the network between you and the machine. The report shows that delay next to them, measured with
  a tiny request.

The report follows [the criteria](criteria.md). It quotes a published quality score for each model, with its source and
date, because this project does not test quality.

[`config/strength.json`](../config/strength.json) holds public scores by domain, from the
[Epoch Capabilities Index](https://epoch.ai/eci) and [Arena](https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset),
both under CC BY 4.0. `uv run bench scores` replaces all of them at once, because both sources recalculate old scores when
new models arrive. For a new model, add its name at each source under `models` first. If a model is listed with several
efforts, the entry with the most votes counts.

### Agents at work

`uv run bench go NAME --agents` adds the tests `agents` and `documents` after the usual ones. The time limit becomes 1.5 hours,
unless you set `--hours`.

An agent, such as one that fixes a bug, takes many steps. Each step sends everything so far again, and adds the result of the
last action. In this test, each agent does one job of 8 steps. It starts with about 8,000 tokens. Each step adds about 2,200
and gets a reply of at most 460, so a job ends near 27,000. EvalScope sends the steps in order, with the server's own replies.

- **Shorter than real work.** [Agents that fixed bugs](https://arxiv.org/abs/2604.22750) averaged about 57,000 tokens a step. Ours
  must fit in the 32,768 tokens that several configurations are started with. A longer job reuses more of its text.
- **No pauses.** A real agent waits while its tools run, so a server may handle more of them than this test shows.
- **Speed limits do not stop these tests**, because nobody waits for each step. They stop at the first failed request, or when
  more users finish less than 10% more. Agents have a table of their own, with steps an hour and
  failed steps.
- **Room for text can be the limit.** llama.cpp shares one room among all agents, set with `--ctx-size` in the configuration.
  When it is full, steps fail, even if the card could do more. The report says so when that is the likely reason.
- **Text read again** is what the engine reports, about 83% in this test if it remembers everything. If it reports nothing, the report shows "-".

## Security

- **Scaleway** (a virtual machine): starts from [our hardened Linux image](#the-linux-image). SSH with keys only, on port
  2222 and from your address only. Every other incoming port is blocked. The tool checks this before it serves a model.
- **Runpod** (a container): SSH with keys only, on a port that Runpod picks. The machine underneath belongs to Runpod and cannot be locked down from
  here, and SSH cannot be limited to one address.
- **Both:** the model server runs as a normal user, not the administrator. It listens on the machine itself only, and you reach it through SSH. The disk is not encrypted
  with a key of yours, and the machine can reach the internet, because it has to download the model.

This is enough for a short test with made-up text. It is not a production setup, so don't send it real company data.

## Images

[`image/Dockerfile`](../image/Dockerfile) adds an SSH server and the router to the official llama.cpp and Ollama images,
and to [Runpod's vLLM image](https://github.com/runpod/containers), which is the official one with security updates. Both
providers use the same images. These are not minimal: they hold everything their makers put in. GitHub builds the result and stores it at `ghcr.io/red64llc/super-local`. The images hold no keys, models or
private data. The model is downloaded when a machine starts. Exact versions are in `config/engines.json`.

### The Linux image

A virtual machine also needs a system to start from. [`image/linux/`](../image/linux) builds it from Debian 13's cloud
image, with the [dev-sec hardening collection](https://github.com/dev-sec/ansible-collection-hardening), a firewall,
automatic security updates, NVIDIA's driver and Docker. It has no passwords and no keys. GitHub starts each new image in a
virtual machine, checks it from inside and outside, and stores it as a
[release file](https://github.com/red64llc/super-local/releases), with a list of every package inside. Compilers, editors
and network tools that the server does not need are removed. There is no GPU in that check.

Scaleway can only import an image from its own storage, so each account needs a copy. `uv run bench image` downloads the
file, checks that it is the expected one, and uploads it. Scaleway does not officially support systems of your own on GPU
machines.

The file includes NVIDIA's driver. Its license lets you "Distribute the SOFTWARE provided for use with operating system
kernels distributed under the terms of an OSI-approved open source license", if the binary files "are not modified in any
way" and the agreement comes with it (section 1.1 d). We install NVIDIA's packages as they are, and the agreement is in the
image, in `/usr/share/doc/nvidia-driver-cuda/copyright`. The kernel module is built from NVIDIA's open source code. The image
is not made or endorsed by Debian or NVIDIA.

The changed SSH port only means fewer automatic login attempts. The key and the firewall are what protect the machine.

## Built with

[EvalScope](https://github.com/modelscope/evalscope) for the load tests, [vLLM](https://github.com/vllm-project/vllm),
[llama.cpp](https://github.com/ggml-org/llama.cpp) and [Ollama](https://github.com/ollama/ollama) to serve the models,
[LiteLLM](https://github.com/BerriAI/litellm) as the router, and [Terraform](https://github.com/hashicorp/terraform) and
[Ansible](https://github.com/ansible/ansible) with the
[dev-sec hardening collection](https://github.com/dev-sec/ansible-collection-hardening) to set up the servers. The vLLM
image builds on [Runpod's](https://github.com/runpod/containers).

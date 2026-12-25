<div align="center">

# super-local

**Which self-hosted AI setup should your company choose?<br>Compare them on cost, speed, load, data security, sovereignty, lock-in and complexity.**

[![Tests](https://github.com/red64llc/super-local/actions/workflows/tests.yml/badge.svg)](https://github.com/red64llc/super-local/actions/workflows/tests.yml)
[![License](https://img.shields.io/badge/license-Apache_2.0-blue.svg)](LICENSE)
[![Pull requests welcome](https://img.shields.io/badge/pull_requests-welcome-brightgreen.svg)](CONTRIBUTING.md)
[![GitHub stars](https://img.shields.io/github/stars/red64llc/super-local?style=social)](https://github.com/red64llc/super-local/stargazers)

[Quick start](#quick-start) · [What is compared](docs/criteria.md) · [How it works](docs/how-it-works.md) · [Contribute](CONTRIBUTING.md)

</div>

> [!IMPORTANT]
> **First runs done, no results published yet.** Two configurations have completed a run on a real GPU: Qwen3.8 27B with
> llama.cpp on an L40S at Runpod, in 4-bit and in 8-bit. The other GPUs, the other engines and Scaleway have not. There is
> nothing here to base a decision on yet. Star or watch the repository to see the first results.

## Why

Plenty of benchmarks say how clever a model is. Few help a technical leader choose how to run one: which GPU, rented from
whom, in which country, at what monthly cost, and how hard it is to leave.

super-local rents a GPU server, puts an open model on it, measures it, and deletes the server. Every configuration
gets the same tests, so you can put them side by side.

<p align="center">
  <img src="docs/images/bench-go-preview.gif" width="600" alt="A terminal running bench go. You pick a configuration from a list with prices, checks pass, and you agree to the cost. Then a stack of colored layers is built: GPU server, engine, model. A growing crowd of small people, from 1 to 64, sends messages to it. At the end the machine is deleted and a table of speeds appears."><br>
  <sub><code>uv run bench go</code>, shortened. This is a rehearsal with stand-ins for the provider and the model: <b>its speeds and costs are not results.</b></sub>
</p>

It does **not** test how good a model's answers are. Try the model on your own tasks before you choose it.

## The layers of a local LLM

<picture>
  <source media="(min-width: 768px)" srcset="docs/images/layers.svg">
  <img src="docs/images/layers-phone.svg" alt="The seven layers of a local LLM, from bottom to top: 1. GPU server, 2. secure Linux image, 3. software stack, 4. open model, 5. router (optional), 6. monitoring and observability (you add this), 7. reporting and audit (you add this).">
</picture>

super-local sets up layers 1 to 5 to benchmark them, and deletes the server afterwards. It can lock down Linux only on a
virtual machine, because a rented container runs on the provider's own system. The router is added only when a
configuration asks for it.

To run a stack every day, you also need layers 6 and 7: monitoring, and records that let you audit it for errors,
compliance and performance. super-local does not include them. The report it writes compares configurations, and is not an
audit of a running system.

## What is compared

| | Question it answers |
|---|---|
| **Cost** | What do I pay per month for the number of replies I need? |
| **Speed** | How long does one person wait for an answer? |
| **Load** | How many requests can it serve at once before people notice? |
| **Recovery** | If the server dies, how long until a new one answers? |
| **Data security** | Who is able to read my prompts and documents? |
| **Sovereignty** | Are the servers and the company behind them in your own region? We test a US company with a US provider, and a European company with a European one |
| **Lock-in** | Can I move to another provider, engine or model? |
| **Complexity** | What does my team have to look after? |

There is no overall score, because a hospital and a startup would weigh these differently.
[The criteria in detail](docs/criteria.md).

## Configurations

Each file in [`configs/`](configs) is one configuration: a machine, a model, and the engine that serves it. The first set
changes one thing at a time, so that a difference in the results has one likely cause.

| Configuration | GPU | Model | Engine | Precision | Worst case, 1 hour |
|---|---|---|---|---|---|
| `fr-l40s-qwen3.8-vllm-8bit` | L40S, Scaleway, France | Qwen3.8 27B | vLLM | 8-bit | $2.41 |
| `us-l40s-qwen3.8-vllm-8bit` | L40S, Runpod, US | Qwen3.8 27B | vLLM | 8-bit | $1.79 |
| `us-l40s-qwen3.8-llamacpp-8bit` | L40S, Runpod, US | Qwen3.8 27B | llama.cpp | 8-bit | $1.79 |
| `us-l40s-qwen3.8-llamacpp-4bit` | L40S, Runpod, US | Qwen3.8 27B | llama.cpp | 4-bit | $1.79 |
| `us-3090-qwen3.8-llamacpp-4bit` | RTX 3090, Runpod, US | Qwen3.8 27B | llama.cpp | 4-bit | $0.90 |
| `us-3090-qwen3.8-ollama-4bit` | RTX 3090, Runpod, US | Qwen3.8 27B | Ollama | 4-bit | $0.90 |
| `us-3090-qwen4-llamacpp-4bit` | RTX 3090, Runpod, US | Qwen4 35B-A3B | llama.cpp | 4-bit | $0.90 |
| `us-pro6000-gpt-oss-120b-vllm` | RTX PRO 6000, Runpod, US | gpt-oss-120b | vLLM | 4-bit | $4.19 |
| `us-l40s-gemma4-llamacpp-4bit` | L40S, Runpod, US | Gemma 4 31B | llama.cpp | 4-bit | $1.79 |
| `us-l40s-nemotron3.5-llamacpp-4bit` | L40S, Runpod, US | Nemotron 3.5 Lightning 30B-A3B | llama.cpp | 4-bit | $1.79 |
| `us-l40s-kimi-linear-llamacpp-4bit` | L40S, Runpod, US | Kimi Linear 48B-A3B | llama.cpp | 4-bit | $1.79 |
| `us-pro6000-mistral-small4-vllm-4bit` | RTX PRO 6000, Runpod, US | Mistral Small 4 119B | vLLM | 4-bit | $4.19 |
| `fr-l40s-ministral3-vllm-8bit` | L40S, Scaleway, France | Ministral 3 14B | vLLM | 8-bit | $2.41 |

The worst case includes storage and half an hour for a slow delete, at prices read on December 24, 2026.

**Note:** on Scaleway, first copy [our hardened Linux image](docs/how-it-works.md#the-linux-image) into your account, once,
with `uv run bench image`. This has not been tried at Scaleway yet.

## Quick start

You need a Mac, Linux or Windows with WSL, plus [uv](https://docs.astral.sh/uv/getting-started/installation/),
[Terraform](https://developer.hashicorp.com/terraform/install) 1.12 or newer, and an SSH client.
With Homebrew, use `brew install hashicorp/tap/terraform`, because Homebrew's own package is no longer updated.

**See what a test would cost.** This is free and needs no account:

```sh
git clone https://github.com/red64llc/super-local
cd super-local
uv sync
uv run bench plan us-3090-qwen3.8-llamacpp-4bit
```

**Make a key.** At [Runpod](https://console.runpod.io), open Settings, then API keys, then Create API key:

| On that screen | Choose |
|---|---|
| Expires | A date. A key that expires does less harm if it leaks |
| Developer API | **Read** and **Write** for **Pods**, **Read** for **Catalog** (shows which GPUs are free), and nothing else |
| GraphQL API | No access |
| Serverless endpoints | No access |

Copy the key when it is shown, and put it in a file named `.env`:

```sh
cp .env.example .env         # then open .env and paste the key after RUNPOD_API_KEY=
uv run bench check runpod    # free: shows whether the key can read
uv run bench stock           # free: shows which configurations can start now
```

Terraform may warn that "Reading the deprecated pod attributes from the GraphQL API failed". That is expected with this key,
and harmless. For Scaleway, see [Keys](docs/how-it-works.md#keys).

**Run it.** One command does everything around a test, and shows the stack being built layer by layer:

```sh
uv run bench go
```

It updates this repository, lists the configurations with their worst-case cost, and checks your Terraform, key and
spending limits. All of that is free. Then it asks. **Only after your yes does it rent a real machine, and the provider
bills you.** An update never overwrites files you changed.

During the load test, each small person is one simulated user:

<p align="center">
  <img src="docs/images/bench-go-64-users.png" width="600" alt="The load test with 64 simulated users. On the left, 64 small people send messages to a smiling stack of layers. On the right are the layers that are running, the number of users and finished replies, and the speed of the tests so far. Below are the time, the cost so far and the highest possible cost."><br>
  <sub>Also from the rehearsal, so the speeds and costs are not results.</sub>
</p>

In a script, or for plain text, use the parts one by one:

```sh
uv run bench run us-3090-qwen3.8-llamacpp-4bit    # paid, and starts without asking
uv run bench check                                # is anything still running?
```

The result and the comparison report are written to `results/`.

> [!WARNING]
> You pay the provider for what you rent. The tool deletes the machine at the end, which has worked at Runpod. It also sets
> a time limit in case your computer fails, but that has not been tried at a real provider yet. After every run, use
> `uv run bench check` and look at the provider's console.
> [What protects you, and what doesn't](docs/how-it-works.md#what-stops-a-surprise-bill).

Your keys stay on your computer. Git ignores `.env`, and nothing in this repository asks you to store a key on GitHub.

## Star the project

If this would help you or your team decide, please [star the repository](https://github.com/red64llc/super-local). It helps
other people find it, and shows us that the comparison is worth extending.

## Contribute

The most useful contributions are a configuration you would like compared, a corrected price or provider fact with its
source, and a result from your own provider account. Start with [CONTRIBUTING.md](CONTRIBUTING.md).

Found a security problem? Please [report it privately](SECURITY.md).

## Built with

[EvalScope](https://github.com/modelscope/evalscope) for the load tests, [vLLM](https://github.com/vllm-project/vllm),
[llama.cpp](https://github.com/ggml-org/llama.cpp) and [Ollama](https://github.com/ollama/ollama) to serve the models,
[LiteLLM](https://github.com/BerriAI/litellm) as the router, and [Terraform](https://github.com/hashicorp/terraform) and
[Ansible](https://github.com/ansible/ansible) with the
[dev-sec hardening collection](https://github.com/dev-sec/ansible-collection-hardening) to set up the servers. The vLLM
image builds on [Runpod's](https://github.com/runpod/containers).

## License

[Apache 2.0](LICENSE). Models and engines have their own licenses. This project is independent, and is not affiliated with
the providers and model makers it compares.

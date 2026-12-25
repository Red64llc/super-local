# Set up your computer and provider

You need a provider account only to run a test. `uv run bench plan NAME` shows what a test would cost at most, and is free
without one.

1. [Install the tools](#1-install-the-tools)
2. Connect [Runpod](#2-connect-runpod) or [Scaleway](#3-connect-scaleway). One is enough
3. [Run a test](#4-run-a-test)

## 1. Install the tools

You need a Mac, Linux or Windows with WSL, and:

- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- [Terraform](https://developer.hashicorp.com/terraform/install) 1.12 or newer. With Homebrew, use
  `brew install hashicorp/tap/terraform`, because Homebrew's own package is no longer updated
- an SSH client

Then get super-local:

```sh
git clone https://github.com/red64llc/super-local
cd super-local
uv sync
cp .env.example .env
```

Your keys go in `.env`. Git ignores that file, so they stay on your computer. Nothing in this repository asks you to store
a key on GitHub. You can also set the same names as environment variables. Make a key only for this tool.

## 2. Connect Runpod

At [Runpod](https://console.runpod.io), open Settings, then API keys, then Create API key:

| On that screen | Choose |
|---|---|
| Expires | A date. A key that expires does less harm if it leaks |
| Developer API | **Read** and **Write** for **Pods**, **Read** for **Catalog** (shows which GPUs are free), and nothing else |
| GraphQL API | No access |
| Serverless endpoints | No access |

Copy the key when it is shown. Open `.env` and paste it after `RUNPOD_API_KEY=`. Then:

```sh
uv run bench check runpod    # free: shows whether the key can read
uv run bench stock           # free: shows which configurations can start now
```

Terraform may warn that "Reading the deprecated pod attributes from the GraphQL API failed". That is expected with this key,
and harmless.

## 3. Connect Scaleway

**This has not been tried at Scaleway yet.**

Use a project of its own, and a key that can only manage Instances, Block Storage and Object Storage in it.
[A copy of that key is placed on the rented machine](how-it-works.md#what-stops-a-surprise-bill), so that the machine can
delete itself. Fill in `SCW_ACCESS_KEY`, `SCW_SECRET_KEY` and `SCW_DEFAULT_PROJECT_ID` in `.env`. Then:

```sh
uv run bench check scaleway  # free: shows whether the key can read
uv run bench image           # once: copies our hardened Linux image into your account
```

Storing [the image](how-it-works.md#the-linux-image) costs cents a month, until `uv run bench image --delete`.

## 4. Run a test

One command does everything around a test, and shows the stack being built layer by layer:

```sh
uv run bench go
```

It updates this repository, lists the configurations with their worst-case cost, and checks your Terraform, key and
spending limits. All of that is free. Then it asks. **Only after your yes does it rent a real machine, and the provider
bills you.** An update never overwrites files you changed.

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
> [What protects you, and what doesn't](how-it-works.md#what-stops-a-surprise-bill).

<div align="center">

# super-local

**Thinking of running your own AI? Get real numbers before you spend real money.**

super-local rents a GPU server, runs an open model on it, measures cost, speed and load,<br>then deletes the server. One command, and our first two tests cost under $1 each.

[![Tests](https://github.com/red64llc/super-local/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/red64llc/super-local/actions/workflows/tests.yml)
[![License](https://img.shields.io/badge/license-Apache_2.0-blue.svg)](LICENSE)
[![Pull requests welcome](https://img.shields.io/badge/pull_requests-welcome-brightgreen.svg)](CONTRIBUTING.md)
[![GitHub stars](https://img.shields.io/github/stars/red64llc/super-local?style=social)](https://github.com/red64llc/super-local/stargazers)

**[See the live results](https://red64llc.github.io/super-local/)** · [Quick start](#quick-start) · [Docs](#docs) · [Contribute](#contribute)

<img src="docs/images/bench-go-preview.gif" width="600" alt="A terminal running bench go. You pick a configuration from a list with prices, checks pass, and you agree to the cost. Then a stack of colored layers is built: GPU server, engine, model. A growing crowd of small people, from 1 to 64, sends messages to it. At the end the machine is deleted and a table of speeds appears.">

<sub><code>uv run bench go</code>, shortened. A rehearsal with stand-ins: <b>its speeds and costs are not results.</b> The real ones are below.</sub>

</div>

## A first real result

The same model, Qwen3.8 27B, on the same rented GPU, an NVIDIA L40S. Only the size of the model file differs:

| | 4-bit | 8-bit |
|---|---|---|
| Requests served at once, within our speed limits | **16** | 8 |
| A reply of about 500 tokens, for one user | **13 s** | 21 s |
| Renting it all month | $806 | $807 |
| Cheaper than Claude Opus 5.6 above | 57,536 replies a month | 57,621 replies a month |

The smaller file served twice as many requests for the same money. What that does to the quality of the answers is not
measured here. And renting isn't always the bargain: a hosted service running the same model is cheaper up to at least
740,000 replies a month.

<sub>One run each, on December 24, 2026, with llama.cpp at Runpod. Costs, also of the tests, are calculated from list prices, without staff time or tax.</sub>

**[Play with the results](https://red64llc.github.io/super-local/)**, or see [what we test next](docs/configurations.md).

## Why super-local

Plenty of benchmarks say how clever a model is. This one helps you choose **how to run it**:

- **Cost, speed and load,** measured or calculated the same way for every setup.
- **Data security and sovereignty:** who can read your data, and which country the servers and the company are in.
- **Lock-in and complexity:** how hard it is to leave, and what your team has to look after.
- **No overall score,** because a hospital and a startup weigh these differently. [How we compare](docs/criteria.md).

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) on a Mac, Linux or Windows with WSL. This is free and
needs no account:

```sh
git clone https://github.com/red64llc/super-local
cd super-local
uv sync
uv run bench plan us-3090-qwen3.8-llamacpp-4bit   # what would this test cost at most?
```

To run a test, [connect your Runpod or Scaleway account](docs/setup.md), then:

```sh
uv run bench go
```

> [!WARNING]
> **A run rents a real machine, and the provider bills you.** `bench go` shows the highest cost and asks first. Runs stop at
> [limits you can change](docs/how-it-works.md#what-stops-a-surprise-bill), and the machine is deleted at the end. Check with
> `uv run bench check` afterwards. Your keys stay on your computer.

## The layers of a local LLM

super-local sets up layers 1 to 5 for a test. To run a stack every day, you add
[layers 6 and 7](docs/how-it-works.md#the-layers).

<p align="center">
  <picture>
    <source media="(min-width: 768px)" srcset="docs/images/layers.svg">
    <img src="docs/images/layers-phone.svg" width="640" alt="The seven layers of a local LLM, from bottom to top: 1. GPU server, 2. secure Linux image, 3. software stack, 4. open model, 5. router (optional), 6. monitoring and observability (you add this), 7. reporting and audit (you add this).">
  </picture>
</p>

## Docs

- [Set up your computer and provider](docs/setup.md)
- [Configurations](docs/configurations.md): the GPUs, models and engines you can test
- [How we compare](docs/criteria.md): the eight criteria, and how each is measured
- [How it works](docs/how-it-works.md): commands, spending limits, security and images

## Contribute

⭐ **If this helps you decide, [star the repository](https://github.com/red64llc/super-local).** It helps other people find it.

The most useful contributions are [a setup you want compared](https://github.com/red64llc/super-local/issues/new/choose), a
corrected price with its source, or a result from your own account. Start with [CONTRIBUTING.md](CONTRIBUTING.md). We follow
a [code of conduct](CODE_OF_CONDUCT.md). Please report security problems [privately](SECURITY.md).

## License

[Apache 2.0](LICENSE). To cite super-local, use [CITATION.cff](CITATION.cff). Models and engines have their own licenses. We
are independent of the providers and model makers we compare. Built with the open-source projects
[listed here](docs/how-it-works.md#built-with).

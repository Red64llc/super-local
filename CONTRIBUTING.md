# Contributing

Thank you for helping. You don't need a provider account or a GPU for most contributions.

## Ways to help

- **Suggest a configuration.** [Open an issue](https://github.com/red64llc/super-local/issues/new/choose) and say which
  decision it would help with.
- **Correct a price or a provider fact.** Include a link to the source and the date you read it.
- **Improve the code or the docs.** For anything large, open an issue first, so that you don't build something we can't take.
- **Run a configuration** with your own provider account and share the result.

## Work on the code

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and an SSH client. A full rehearsal of a run also
needs Docker, and is skipped without it.

```sh
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

The tests are free. They use stand-ins, never a real provider, and must stay that way. Pull requests run the same tests,
without access to any provider key.

## Add a configuration

1. Copy a file in `configs/` and change it. Its name says the country, GPU, model, engine and precision.
2. Add a new machine to `config/machines.json` or a new model to `config/models.json`, with the price or license source.
3. Run `uv run bench plan NAME`. It is free, and refuses a model that does not fit the GPU.

## Add a scenario

The first page starts from what a company wants to do. Each scenario is an entry in `config/scenarios.json`, without code:

- `sentence`: what the reader wants, with `{name}` for the one number the reader fills in. Give the other `inputs` `"more": true`,
  and they move to the details.
- `basis`: what the price rests on or leaves out, shown under it. `covers` and `extra` add a few words to the price itself.
- `jobs`: how much text one piece of work takes, and which inputs to multiply it by. `why` says where the figure comes from.
- `need`: the model that an option must be as strong as, in one `domain` of `config/strength.json`.
- An input without a published source gets a `guess` that says so.

See it with `uv run bench site`.

## Rules for results

1. **Never edit a result.** Send the file the tool wrote, even if a number looks bad. If you think it is wrong, say why.
2. **Rent the machine yourself and pay with your own account.** You are responsible for what it costs.
3. **Keep keys out.** Check your files and commits for keys, addresses and project IDs before you push.
4. **Facts need a source.** "Unknown" is a good answer. A guess is not.

## What we won't take

- Tests of how good a model's answers are. Other projects do that well.
- A single score or ranking across all criteria.
- Results that come from a provider's own marketing.

By contributing, you agree that your work is released under the [Apache 2.0 license](LICENSE), and to follow the
[code of conduct](CODE_OF_CONDUCT.md).

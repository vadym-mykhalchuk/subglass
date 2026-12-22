# Contributing

You need Windows 10 or 11 and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync --extra dev
uv run ruff check src tests benchmarks scripts
uv run ruff format --check src tests benchmarks scripts
uv run mypy src/
uv run pytest -m "not slow_model"
```

Tests marked `slow_model` use the real models and skip themselves when these are not downloaded.

- One task, one branch: `feat/T06-glossary-engine`, `fix/hotkey-conflict`.
- Commit messages follow Conventional Commits: `fix(asr): reset prompt after two rejections`.
- Never commit API keys, model weights or recordings of other people's talks.
- **New terms:** see [docs/glossary_authoring.md](docs/glossary_authoring.md).
- **New translator:** implement the `TranslationProvider` protocol from
  [`mt/base.py`](src/subglass/mt/base.py), and add it to `PipelineFactory.provider` in
  [`app.py`](src/subglass/app.py) and to `mt_provider` in
  [`config/schema.py`](src/subglass/config/schema.py).

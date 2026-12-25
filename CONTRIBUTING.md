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

To build the CPU installer, also install NSIS 3:

```powershell
$env:SUBGLASS_BUILD_VARIANT = "cpu"
uv run pyinstaller packaging/subglass.spec --noconfirm
uv run python scripts/build_installer.py --compiler "C:\Program Files (x86)\NSIS\makensis.exe"
```

- `ruff` refuses a function with more than 10 branches. Split it into steps with names.
- One change, one branch: `feat/glossary-engine`, `fix/hotkey-conflict`.
- Commit messages follow Conventional Commits: `fix(asr): reset prompt after two rejections`.
- Never commit API keys, model weights or recordings of other people's talks.
- **New terms:** see [docs/glossary_authoring.md](docs/glossary_authoring.md).
- **New translator:** implement the `TranslationProvider` protocol from
  [`mt/base.py`](src/subglass/mt/base.py), and add it to `PipelineFactory.provider` in
  [`pipeline/factory.py`](src/subglass/pipeline/factory.py) and to `mt_provider` in
  [`config/schema.py`](src/subglass/config/schema.py).

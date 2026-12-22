# SubGlass

Live translated subtitles for whatever your Windows PC is playing. IT terms stay in English:
*"Two threads entered a deadlock"* becomes *"Дві гілки увійшли у **deadlock**"*, not
*"у глухий кут"*.

![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![Windows 10/11](https://img.shields.io/badge/windows-10%20%7C%2011-0078d6)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

- **Works with any sound**: a browser tab, a call, a video player. It listens to the system output,
  not the microphone.
- **Runs on your computer.** Recognition and translation are local. Nothing is sent anywhere, and
  transcripts are not saved unless you ask for it.
- **Stays out of the way.** The mouse clicks through the subtitles. Press `Win+Alt+S` to move them or
  to hover over a term and read its definition.
- **Knows 120 IT terms** and when to leave them alone: a *closure* in JavaScript is locked, a *road
  closure* is translated. [Add your own](docs/glossary_authoring.md).

## Quick start

You need Windows 10 or 11 and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```powershell
uv sync
uv run subglass models prefetch --profile cpu
uv run subglass run
```

The download is about 800 MB. With an NVIDIA card, use `uv sync --extra cuda` and `--profile gpu`.

| Hotkey | Action |
| :--- | :--- |
| `Win+Alt+S` | Switch between click-through and interactive mode |
| `Win+Alt+P` | Pause and resume |
| `Win+Alt+H` | Hide and show |

The tray menu does the same, and also changes the language (Ukrainian, Polish, Russian, or English
without translation), turns on glosses such as `closure (замикання)`, hides the subtitles
from screenshots and screen sharing, and quits. All settings are in
`%LOCALAPPDATA%\SubGlass\config.toml`.

## How it works

```mermaid
flowchart LR
    A[CaptureThread<br/>WASAPI loopback] --> B[VadChunkerThread<br/>Silero VAD]
    B --> C[AsrWorkerThread<br/>faster-whisper]
    C --> D[TranslationGlossaryThread<br/>lock, translate, restore]
    D --> E[Main thread<br/>PyQt6 overlay]
```

Before translation each term is replaced with a token the model copies as is, and afterwards the term
is put back. If the model loses the token, the term is repaired or appended. Details:
[docs/architecture.md](docs/architecture.md).

## Measured latency

Intel i5-12450HX laptop, no NVIDIA card, `small.en` + opus-mt, 12 iterations of
`benchmarks/latency_bench.py --profile cpu`. Median / 95th percentile, ms:

| Stage | 2.9 s sentence | 10.2 s sentence |
| :--- | ---: | ---: |
| Speech recognition | 1587 / 1630 | 1950 / 2009 |
| Glossary and translation | 52 / 62 | 225 / 238 |
| Painting | 1.2 / 1.8 | 1.4 / 2.0 |
| **From the end of speech to the screen**, with the 480 ms pause detection | **2114 / 2167** | **2653 / 2718** |

Peak memory is 750 MB. Long sentences meet the [specification](docs/spec/TECHNICAL_SPECIFICATION.md);
short ones miss its 0.9 s recognition target, because Whisper always processes a 30-second window.
With other programs open the same laptop needed about 0.6 s more.

**Not measured:** the GPU profile. It is implemented and tested with fakes, but there was no NVIDIA
card to run it on. The same goes for DeepL and OpenAI, which need a paid key.

### On real speakers

Two-minute excerpts of four conference talks by non-native speakers, compared with human-checked
subtitles (`benchmarks/messy_speech.py`). The last two talks were not used for tuning.

| Talk | Wrong words | IT terms kept | Lines in Russian, before → now |
| :--- | ---: | ---: | ---: |
| [Practical Cache Attacks](https://media.ccc.de/v/36c3-10884-practical_cache_attacks_from_the_network_and_bad_cat_puns) | 5 % | 17 of 17 | 3 → 0 |
| [Leaving legacy behind](https://media.ccc.de/v/36c3-11172-leaving_legacy_behind) | 10 % | 5 of 5 | 2 → 0 |
| [SELECT code_execution](https://media.ccc.de/v/36c3-10701-select_code_execution_from_using_sqlite) | 6 % | 4 of 4 | 1 → 0 |
| [TrustZone is not enough](https://media.ccc.de/v/34c3-8831-trustzone_is_not_enough) | 25 % | 3 of 3 | 0 → 0 |

A very strong accent together with loud voices around still defeats `small.en`: in a synthetic check
only 3 of 16 terms survived. Lines the recogniser doubts are grey and start with `≈`.

## Cloud translation (optional)

```powershell
uv run keyring set SubGlass deepl_api_key
```

Then set `mt_provider = "cloud_deepl"` under `[translation]`. For an OpenAI-compatible service store
`openai_api_key`, choose `cloud_openai`, and set `OPENAI_BASE_URL` and `SUBGLASS_OPENAI_MODEL` if
needed. When the cloud fails, SubGlass falls back to the local model.

## Models and licences

The code is MIT. Models are downloaded separately and keep their own licences:

| Model | Used for | Licence |
| :--- | :--- | :--- |
| Whisper `small.en`, `small`, `large-v3-turbo` | Speech recognition | MIT |
| Silero VAD v5 | Speech detection | MIT |
| opus-mt-en-uk | English to Ukrainian | CC-BY-4.0 |
| NLLB-200 distilled 600M | All other languages | **CC-BY-NC-4.0, non-commercial use only** |

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md), the [changelog](CHANGELOG.md) and the
[original specification](docs/spec/README.md). To build the program:

```powershell
$env:SUBGLASS_BUILD_VARIANT = "cpu"
uv run pyinstaller packaging/subglass.spec --noconfirm
```

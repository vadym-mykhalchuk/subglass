# SubGlass

**Live translated subtitles for anything your Windows PC is playing, with IT terms left in English.**

[![CI](https://github.com/vadym-mykhalchuk/subglass/actions/workflows/ci.yml/badge.svg)](https://github.com/vadym-mykhalchuk/subglass/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![Windows 10/11](https://img.shields.io/badge/windows-10%20%7C%2011-0078d6)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

![SubGlass translates a conference talk into Ukrainian while the speaker is talking. The terms "cache" and "cache hit" stay in English and are highlighted, and pointing at one shows its definition.](docs/media/demo.gif)

Recorded in real time, not sped up, on a laptop without an NVIDIA card.

<details>
<summary><b>Watch 20 seconds with sound</b></summary>

https://github.com/user-attachments/assets/407e0a64-bac7-4e56-9215-e3f96e5dbb17

</details>

<sub>Talk: [Practical Cache Attacks from the Network and Bad Cat Puns](https://media.ccc.de/v/36c3-10884-practical_cache_attacks_from_the_network_and_bad_cat_puns)
by Michael Kurth, 36C3, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Excerpt, resized, subtitles added.</sub>

## Why

Ordinary translation breaks technical talks, because it translates the terms too. The same model with
and without the SubGlass glossary, into Ukrainian:

| Speaker says | Translation model alone | SubGlass |
| :--- | :--- | :--- |
| Two threads entered a deadlock. | Дві нитки увійшли до мертвого шлюзу.<br/><sub>*…entered a dead airlock*</sub> | Дві нитки ввійшли в **deadlock**. |
| We use sharding to split the database. | Ми використовуємо пересадку, щоб розділити базу даних.<br/><sub>*We use a transplant…*</sub> | Ми використовуємо **sharding**, щоб розділити базу даних. |
| Kubernetes restarts the pod. | Kubernetes перезапускає капсулу.<br/><sub>*…restarts the capsule*</sub> | **Kubernetes** перезапускає **pod**. |
| The road closure lasts until Monday. | Дорога закривається до понеділка. | Дорога закривається до понеділка.<br/><sub>*not a JavaScript closure, so it is translated*</sub> |

## What it does

- **Translates while people are still talking.** A word appears about a second after it is spoken. Grey
  words may still change, white ones are confirmed.
- **Works with any sound**: a browser tab, a call, a video player. It listens to the system output,
  not the microphone.
- **Runs on your computer.** Recognition and translation are local. Nothing is sent anywhere, and
  transcripts are not saved unless you ask for it.
- **Stays out of the way.** The mouse clicks through the subtitles.
- **Knows 120 IT terms** and when to leave them alone. [Add your own](docs/glossary_authoring.md).

Press `Win+Alt+S` to move the subtitles, or point at a term to read what it means:

![The term "cache hit" with a tooltip that defines it in Ukrainian](docs/media/definition.png)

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

The tray menu does the same, and also changes the language: Ukrainian, Polish, Russian, or English
without translation. All settings are in `%LOCALAPPDATA%\SubGlass\config.toml`.

![Tray menu with the subtitle languages open](docs/media/tray.png)

## How it works

```mermaid
flowchart LR
    A[CaptureThread<br/>WASAPI loopback] --> B[VadChunkerThread<br/>Silero VAD]
    B --> C[AsrWorkerThread<br/>faster-whisper]
    C --> D[TranslationGlossaryThread<br/>lock, translate, restore]
    D --> E[Main thread<br/>PyQt6 overlay]
```

One process, five threads, bounded queues between them. More in
[docs/architecture.md](docs/architecture.md).

### What was hard

- **Translation models break placeholders.** Each term is swapped for a token before translation and
  put back afterwards. opus-mt damaged 7 of 27 tokens that looked like `GLOSS00`, and none of 27 that
  looked like `GL0`. If a token still gets lost, the term is added to the end of the line.
- **Waiting for the end of a phrase made every word about 5 s late.** Whisper pads each phrase to 30 s,
  so it was too slow to run more often. Most of the padding is now cut off, which makes it two to three
  times faster, and the phrase is translated again every half a second.
- **People do not speak in sentences.** Cutting at every short pause turned hesitant speech into
  48 fragments. Waiting 480 ms instead of 320 ms gave 14 lines.
- **Whisper makes things up.** It adds "Thanks for watching!" over music and repeats a misheard phrase
  for several lines. Only confident lines now serve as context for the next one, and lines it doubts
  are grey and start with `≈`.
- **Ukrainian output slipped into Russian** in 19 of 112 lines from unfinished sentences. Russian words
  are now forbidden while decoding, at no measurable cost.

## Results

| What was measured | Result |
| :--- | :--- |
| Delay from a spoken word to the screen | **0.8–1.0 s** for half of the words on four real talks |
| IT terms kept on the same talks | **28 of 28** |
| Wrong words on the same talks | 5 %, 6 %, 7 %, and 24 % |
| Peak memory | 750 MB |
| Tests | 240, with 90 % coverage |

Measured on an Intel i5-12450HX laptop without an NVIDIA card, using Whisper `small.en` and opus-mt.

<details>
<summary>Delay, talk by talk</summary>

From the moment a word is spoken to the moment its translation is on the screen. The last
column is the version before live translation, which waited for whole phrases.

| Talk | Half of the words | Slowest 10 % | Half of the words, before |
| :--- | ---: | ---: | ---: |
| Practical Cache Attacks | 0.8 s | from 1.4 s | 4.3 s |
| Leaving legacy behind | 1.0 s | from 1.7 s | 6.3 s |
| SELECT code_execution | 0.9 s | from 1.8 s | 5.8 s |
| TrustZone is not enough | 0.8 s | from 2.4 s | 4.6 s |

45 seconds of each talk in `benchmarks/messy_speech.py`, which plays the audio against a simulated clock
and the real models. While somebody speaks, SubGlass keeps about 4 of the 12 processor threads busy.

Other heavy programs slow it down: with a game running, half of the words of the last talk took up to
1.7 s. Over two minutes the delay did not grow.

</details>

<details>
<summary>Accuracy, talk by talk</summary>

Two-minute excerpts of four conference talks by non-native speakers, compared with human-checked
subtitles (`benchmarks/messy_speech.py`). The last two talks were used only to choose
how much padding to cut off.

| Talk | Wrong words | IT terms kept | Lines in Russian, before → now |
| :--- | ---: | ---: | ---: |
| [Practical Cache Attacks](https://media.ccc.de/v/36c3-10884-practical_cache_attacks_from_the_network_and_bad_cat_puns) | 5 % | 15 of 15 | 3 → 0 |
| [Leaving legacy behind](https://media.ccc.de/v/36c3-11172-leaving_legacy_behind) | 7 % | 5 of 5 | 2 → 0 |
| [SELECT code_execution](https://media.ccc.de/v/36c3-10701-select_code_execution_from_using_sqlite) | 6 % | 4 of 4 | 1 → 0 |
| [TrustZone is not enough](https://media.ccc.de/v/34c3-8831-trustzone_is_not_enough) | 24 % | 4 of 4 | 0 → 0 |

</details>

## Limits

- Every minute or two Whisper starts to repeat itself on a phrase. SubGlass notices and recognises the
  phrase again, so that one appears 3 to 5 seconds late.
- A very strong accent together with loud voices around defeats `small.en`: in a synthetic check only
  3 of 16 terms survived.
- Names and terms that are not in the glossary can come out wrong. In the talk above, the attack
  *Prime and Probe* was once translated as a person called Pierre.
- The GPU profile, DeepL, and OpenAI are tested with fakes only. There was no NVIDIA card or paid key
  to run them on.

<details>
<summary>Cloud translation (optional)</summary>

```powershell
uv run keyring set SubGlass deepl_api_key
```

Then set `mt_provider = "cloud_deepl"` under `[translation]`. For an OpenAI-compatible service store
`openai_api_key`, choose `cloud_openai`, and set `OPENAI_BASE_URL` and `SUBGLASS_OPENAI_MODEL` if
needed. When the cloud fails, SubGlass falls back to the local model.

</details>

<details>
<summary>Models and their licences</summary>

Models are downloaded separately and keep their own licences:

| Model | Used for | Licence |
| :--- | :--- | :--- |
| Whisper `small.en`, `small`, `large-v3-turbo` | Speech recognition | MIT |
| Silero VAD v5 | Speech detection | MIT |
| opus-mt-en-uk | English to Ukrainian | CC-BY-4.0 |
| NLLB-200 distilled 600M | All other languages | **CC-BY-NC-4.0, non-commercial use only** |

</details>

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [changelog](CHANGELOG.md). To build the program:

```powershell
$env:SUBGLASS_BUILD_VARIANT = "cpu"
uv run pyinstaller packaging/subglass.spec --noconfirm
```

The code is under the [MIT licence](LICENSE). The demo in `docs/media` is under CC BY 4.0, like the
talk it shows.

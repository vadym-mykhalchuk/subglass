**English** · [Українська](README.uk.md) · [Русский](README.ru.md)

# SubGlass

**Live subtitles for anything your Windows PC plays. SubGlass translates English and explains IT terms.**

[![CI](https://github.com/vadym-mykhalchuk/subglass/actions/workflows/ci.yml/badge.svg)](https://github.com/vadym-mykhalchuk/subglass/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/vadym-mykhalchuk/subglass)](https://github.com/vadym-mykhalchuk/subglass/releases/latest)
![Windows 10/11](https://img.shields.io/badge/windows-10%20%7C%2011-0078d6)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

![An English talk with live Ukrainian subtitles. Pointing at the blue term "SSH" opens a card that explains it, a click pins the card, and then it is dragged aside.](docs/media/demo.gif)

Recorded in real time on a laptop without an NVIDIA card, with **Fast** recognition.

## [Download for Windows](https://github.com/vadym-mykhalchuk/subglass/releases/latest/download/SubGlass-Setup.exe)

101 MB · Windows 10/11 x64 · no account and no administrator rights needed

1. Run `SubGlass-Setup.exe` and open SubGlass. It starts in Ukrainian: choose **English** in the top right corner.
2. Press **Start captions**. The first start downloads about 800 MB of models.
3. Play a video in English. For Ukrainian or Russian speech, set **Video language** first.

The full video, 67 seconds with sound:

https://github.com/user-attachments/assets/f1c0e207-491c-4cd9-b9e5-5cea42bccdfb

Other ways to install, moving to another drive and cloud translation: [docs/setup.md](docs/setup.md).

## What it does

- **Translates while people are still talking.** English becomes Ukrainian, Russian or Polish on the go, or stays as English captions.
- **Works with any sound.** A browser tab, a call, a video player. It listens to what the computer plays, never to the microphone.
- **Runs on your computer.** Speech and text are not saved, and they are sent nowhere unless you connect a cloud translator.
- **Understands Ukrainian and Russian speech.** It shows the words as they were said, or translates them.
- **Explains 2,215 IT terms.** Point at a blue word to open its card. Click the card to pin it, drag it anywhere, click again to close it.
- **Stays out of the way.** The mouse clicks through the subtitles.

![A Ukrainian video with Ukrainian subtitles. The card of the word "репозиторій" explains what a repository is.](docs/media/definition.jpg)

The window, the menus and the cards are in English, Ukrainian and Russian:

![The SubGlass window in English, Ukrainian and Russian](docs/media/languages.png)

## Is it safe?

- The code is open, and GitHub builds the installer straight from it.
- No microphone, no autostart, no statistics. The internet is only needed to download the models. If you like, you can connect translation through DeepL or OpenAI with your own key, but it is off to begin with.
- [VirusTotal report for 0.4.4](https://www.virustotal.com/gui/file/f815cbc02fb095242834feb6272485342c48423448afe24fa11e17c536ebdd5e): 0 of the 64 antiviruses that finished the scan found a threat.
- Windows may warn about an unknown publisher, because the installer is not signed yet: [Code signing policy](SECURITY.md#code-signing-policy).
- Task Manager calls the program Python, because it runs in the official `pythonw.exe` signed by the Python Software Foundation.

[SECURITY.md](SECURITY.md) shows how to check the file and lists everything the program does on your computer.

## Which recognition to choose

**Speech recognition** sets the model that listens. The times are for one Ukrainian or Russian phrase on an Intel i5-12450HX.

| Choice | Download | Time | Good for |
| :--- | ---: | ---: | :--- |
| **Fast** | 670 MB | 0.4 s | The least delay. English and Ukrainian speech only |
| **Standard** | 490 MB | 1 s | Everything else, including Russian. Chosen at first |
| **Light** | 150 MB | 0.4 s | Weak computers. Clearly more mistakes |
| **Powerful** | 1.6 GB | 3.3 s | The fewest mistakes. Too slow for live subtitles without an NVIDIA card |

- **Automatic** in **Video language** tells English, Ukrainian and Russian apart by itself, up to one phrase late. It cannot use **Fast**.
- **No translation (UKR, RUS)** keeps Ukrainian and Russian speech in its own language. Turn it off to have it translated: that is another 630 MB.
- **Speech topic** helps with special words. **General** turns this help off.
- **Term translations** adds the Ukrainian or Russian name in brackets: `closure (замикання)`.

| Shortcut | Action |
| :--- | :--- |
| `Win+Alt+S` | Move or resize the subtitles, and lock them again |
| `Win+Alt+P` | Pause and resume |
| `Win+Alt+H` | Hide and show |

If a shortcut is taken, SubGlass picks another one and shows it in the window.

## Why a glossary

Ordinary translation translates the terms too, and a technical talk stops making sense. The same model
with and without the SubGlass glossary, into Ukrainian:

| Speaker says | Translation model alone | SubGlass |
| :--- | :--- | :--- |
| Two threads entered a deadlock. | Дві нитки увійшли до мертвого шлюзу.<br/><sub>*…entered a dead airlock*</sub> | Дві нитки ввійшли в **deadlock**. |
| We use sharding to split the database. | Ми використовуємо пересадку, щоб розділити базу даних.<br/><sub>*We use a transplant…*</sub> | Ми використовуємо **sharding**, щоб розділити базу даних. |
| Kubernetes restarts the pod. | Kubernetes перезапускає капсулу.<br/><sub>*…restarts the capsule*</sub> | **Kubernetes** перезапускає **pod**. |
| The road closure lasts until Monday. | Дорога закривається до понеділка. | Дорога закривається до понеділка.<br/><sub>*not a JavaScript closure, so it is translated*</sub> |

A *cookie* in a browser is a term, one in a jar is not. You can [add your own terms](docs/glossary_authoring.md).

## How it works

```mermaid
flowchart LR
    A[CaptureThread<br/>WASAPI loopback] --> B[VadChunkerThread<br/>Silero VAD]
    B --> C[AsrWorkerThread<br/>faster-whisper or Parakeet]
    C --> D[TranslationGlossaryThread<br/>lock, translate, restore]
    D --> E[Main thread<br/>PyQt6 overlay]
```

One process, five threads, bounded queues between them. More in [docs/architecture.md](docs/architecture.md).

### What was hard

- **Translation models break placeholders.** Each term is swapped for a token before translation and put back
  afterwards. opus-mt damaged 7 of 27 tokens that looked like `GLOSS00`, and none of 27 that looked like `GL0`.
- **Waiting for the end of a phrase made every word about 5 s late.** Whisper pads each phrase to 30 s, so it was
  too slow to run more often. Without most of the padding it is two to three times faster, and the phrase is
  translated again every half a second.
- **People do not speak in sentences.** Cutting at every short pause turned hesitant speech into 48 fragments.
  Waiting 480 ms instead of 320 ms gave 14 lines.
- **Whisper makes things up.** It adds "Thanks for watching!" over music. Now only confident lines serve as context
  for the next one, and doubtful lines are grey and start with `≈`.
- **Ukrainian output slipped into Russian** in 19 of 112 lines from unfinished sentences. Russian words are now
  forbidden while decoding, at no measurable cost.

### Results

Four real conference talks by non-native speakers, version 0.4.2, the same laptop. Talk by talk: [docs/benchmarks.md](docs/benchmarks.md).

| What was measured | Standard | Fast |
| :--- | ---: | ---: |
| Delay from a spoken word to the subtitles, half of the words | 1.7–2.2 s | 0.8–1.1 s |
| Wrong words in English | 6 %, 10 %, 7 %, 25 % | 7 %, 9 %, 7 %, 34 % |
| IT terms recognised | 40 of 42 | 39 of 42 |
| Memory, version 0.4.3 | 0.7 GB | 1.1–1.3 GB |

456 tests run on Windows and cover more than 90 % of the code.

### Limits

- It makes mistakes. A strong accent, noise and unfinished phrases make more of them, and names suffer the most.
- With **Fast** more words change while you read, and a very strong accent gives more mistakes than with **Standard**. With **Automatic** the first phrase in a new language can come out in the wrong one.
- One phrase is recognised in one language, so an English quote inside a Russian sentence can come out wrong.
- Terms in Ukrainian and Russian speech are found by the names in the glossary. In 270 machine-translated sentences
  that was 81 of 164 terms in Ukrainian and 119 in Russian. The rest had another name there.
- Heavy programs slow it down: a running game doubled the delay.
- The NVIDIA version, DeepL and OpenAI are checked only with stand-ins. There was no NVIDIA card or paid key to run them on.

<details>
<summary>Models and their licences</summary>

Models are downloaded separately and keep their own licences:

| Model | Used for | Licence |
| :--- | :--- | :--- |
| Whisper `base.en`, `base`, `small.en`, `small`, `large-v3-turbo` | Speech recognition | MIT |
| [Parakeet TDT 0.6B v3 UK](https://huggingface.co/ihnatov-yuri/parakeet-tdt-0.6b-v3-uk) by Yurii Ihnatov, based on [NVIDIA's model](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3), as [int8 ONNX by byte24](https://huggingface.co/byte24/parakeet-tdt-0.6b-v3-uk-int8-sherpa) | Fast recognition of Ukrainian | CC-BY-4.0 |
| [Parakeet Unified 0.6B](https://huggingface.co/nvidia/parakeet-unified-en-0.6b) by NVIDIA, as [int8 ONNX by csukuangfj](https://huggingface.co/csukuangfj2/sherpa-onnx-nemo-parakeet-unified-en-0.6b-int8-non-streaming) | Fast recognition of English | [NVIDIA Open Model License](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/) |
| Silero VAD v5 | Speech detection | MIT |
| opus-mt-en-uk | English to Ukrainian | CC-BY-4.0 |
| [quickmt-en-ru](https://huggingface.co/quickmt/quickmt-en-ru) | English to Russian | CC-BY-4.0 |
| NLLB-200 distilled 600M | All other languages | **CC-BY-NC-4.0, non-commercial use only** |

</details>

## Development

Written in Python 3.14 and PyQt6. You need [uv](https://docs.astral.sh/uv/getting-started/installation/), and NSIS 3 for the installer.

```powershell
uv sync --extra dev --locked
uv run --no-sync subglass run
```

[CONTRIBUTING.md](CONTRIBUTING.md) has the checks and how to build the installer, the [changelog](CHANGELOG.md) has the history.

## Licence

The code is under the [MIT licence](LICENSE). The ready program also contains libraries under their own licences, for example PyQt6 under GPL v3. The demo in `docs/media` is under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) and uses excerpts, with subtitles added, from:

- [Practical Cache Attacks from the Network and Bad Cat Puns](https://media.ccc.de/v/36c3-10884-practical_cache_attacks_from_the_network_and_bad_cat_puns) by Michael Kurth, 36C3, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- [Wikidata video tutorial](https://commons.wikimedia.org/wiki/File:Wikidata_%E2%80%93_Wikimedia_Ukraine_2024_video_tutorial.webm) by Wikimedia Ukraine, instructor Anton Obozhyn, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)

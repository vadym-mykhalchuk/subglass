# SubGlass

**Live translated subtitles for anything your Windows PC is playing, with IT terms left in English.**

[![CI](https://github.com/vadym-mykhalchuk/subglass/actions/workflows/ci.yml/badge.svg)](https://github.com/vadym-mykhalchuk/subglass/actions/workflows/ci.yml)
![Python 3.14](https://img.shields.io/badge/python-3.14-blue)
![Windows 10/11](https://img.shields.io/badge/windows-10%20%7C%2011-0078d6)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

## [Завантажити для Windows · Download for Windows](https://github.com/vadym-mykhalchuk/subglass/releases/latest/download/SubGlass-Setup.exe)

**Windows 10/11 x64** · CPU · Per-user installation · No Python or account needed

1. Запустіть `SubGlass-Setup.exe`. Починаючи з 0.4.2, можна вибрати папку встановлення й ярлики. На останньому екрані позначте **Запустити SubGlass** або відкрийте програму пізніше через ярлик.
2. Натисніть **Увімкнути субтитри** та ввімкніть відео англійською. Для перекладу українською потрібні близько 797 МБ моделей один раз.
3. Відео російською чи українською? Виберіть **Мова відео → Автоматично**: побачите весь текст із картками термінів.

Run the installer. In 0.4.2 and later, choose a folder and shortcuts, then select **Run SubGlass** or use a shortcut later.
In SubGlass, choose **English** in the top right, then **Start captions**.
Play an English video through your usual speakers or headphones. For Russian or Ukrainian videos set **Video language**.
[Release notes, checksums and portable builds](https://github.com/vadym-mykhalchuk/subglass/releases/latest)

### Чи це безпечно? · Is it safe?

Код відкритий, а інсталятор GitHub збирає прямо з нього. SubGlass не просить прав адміністратора, не вмикає мікрофон,
не запускається разом із Windows і не збирає статистику. Звук обробляється на вашому комп'ютері й не зберігається.
Інтернет потрібен для завантаження моделей і для хмарного перекладу, якщо ви його увімкнули.

Програма працює через офіційний `pythonw.exe` із цифровим підписом Python Software Foundation, тому в Диспетчері завдань вона називається Python.
Windows може попередити про невідомого видавця, бо в інсталятора немає платного сертифіката підпису.
[Звіт VirusTotal для версії 0.4.2](https://www.virustotal.com/gui/file/f7da4e728f7e025b4e41c75970bec814426d8ed1674627ba89381b3dcbf553fa): загрозу знайшли 0 із 57 антивірусів, які завершили перевірку.
Як перевірити завантажений файл і що саме програма робить на комп'ютері, описано в [SECURITY.md](SECURITY.md).

The code is open, and GitHub builds the installer straight from it. No administrator rights, microphone, autostart, or
telemetry. SubGlass runs in the official `pythonw.exe`, signed by the Python Software Foundation, so Task Manager calls
it Python. Windows may warn about an unknown publisher, because the installer has no paid signing certificate.
[VirusTotal report for 0.4.2](https://www.virustotal.com/gui/file/f7da4e728f7e025b4e41c75970bec814426d8ed1674627ba89381b3dcbf553fa): 0 of the 57 antiviruses that finished the scan found a threat.
[SECURITY.md](SECURITY.md) shows how to check the file and lists everything the program does on your computer.

<details>
<summary>Installation and shortcuts (0.4.2 and later)</summary>

Choose a new or empty folder you can write to, such as `D:\Apps\SubGlass`.
The default is `%LOCALAPPDATA%\Programs\SubGlass`. Updates reuse the existing folder. To move the
app, exit it from the tray, uninstall it and install it again in the new location. Settings and
downloaded models stay in `%LOCALAPPDATA%\SubGlass` on the original drive.

Only the Start menu shortcut is selected on a new installation. Updates keep the shortcuts you still
have. Uncheck a shortcut to remove it. If you choose neither, open `SubGlass.cmd` in the
installation folder. Exit SubGlass from the tray before updating.

For unattended setup, use `/S` with optional `/DESKTOP` or `/NODESKTOP` and `/STARTMENU` or
`/NOSTARTMENU`. Silent setup never launches the app. For an isolated installation in a separate
folder, `/NOINTEGRATION` skips shortcuts and Windows registration.

</details>

![SubGlass translates a conference talk into Ukrainian while the speaker is talking. The terms "cache" and "cache hit" stay in English and are highlighted, and pointing at one shows its definition.](docs/media/demo.gif)

Recorded in real time, not sped up, on a laptop without an NVIDIA card.

<details>
<summary><b>Watch 45 seconds with sound: setup, then a live talk</b></summary>

https://github.com/user-attachments/assets/1d8d187f-fe3a-433a-8f8b-9a6e3eadc994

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

- **Translates while people are still talking.** Words appear once two versions in a row agree on them,
  so the line you are reading rarely changes.
- **Works with any sound**: a browser tab, a call, a video player. It listens to the system output,
  not the microphone.
- **Runs on your computer.** Recognition and translation run locally by default, and
  transcripts are not saved unless you ask for it.
- **Stays out of the way.** The mouse clicks through the subtitles.
- **Understands English, Russian and Ukrainian speech.** It can tell them apart by itself. Russian and Ukrainian
  speech stays in its own language with a card for every IT term, or gets translated: you choose.
- **Explains 2,215 IT terms**, from CPU caches and compilers to AI, graphics and cryptography, and leaves the same words alone in everyday speech:
  a *cookie* in a browser is a term, one in a jar is not. [Add your own](docs/glossary_authoring.md).

Point at a blue term to open a card with its definition. The mouse still clicks through the subtitles.
Click the card to pin it: it stays when the subtitles change, and you can drag it anywhere. Click it again to close it.
Choose **Move** or press the active move shortcut to reposition or resize the subtitles.
The window and the menus are in Ukrainian, Russian or English: pick the language in the top right corner.
The definitions are in the language of the subtitles.
**Term translations** adds the Ukrainian or Russian name in brackets: `closure (замикання)`.

![Pointing at the term "cache hit" opens a card with its Ukrainian name and definition](docs/media/definition.png)

![The control panel in Ukrainian, Russian and English, each with the card of the term "cache" in that language](docs/media/languages.png)

## Using SubGlass

<img src="docs/media/setup.png" alt="Ukrainian control panel with a live subtitle preview and a fallback shortcut" width="540">

**Video language** is English at first. **Automatic** switches between English, Russian and Ukrainian by itself, up to one phrase late.
With **No translation (UKR, RUS)** on, Russian and Ukrainian speech is shown as it was said, and *кэш* opens the card of *cache*. Turn it off to have it translated: the model for that is another 630 MB.

**Speech recognition** sets how strong a model to download. The old one keeps working until the new one is ready.

| Choice | Model | Download | A Russian or Ukrainian phrase on an i5-12450HX |
| :--- | :--- | ---: | :--- |
| Light | Whisper `base` | 150 MB | 0.4 s, and clearly more mistakes, above all in Ukrainian |
| Standard | Whisper `small` | 490 MB | 1 s |
| Fast | Parakeet TDT 0.6B v3 | 670 MB | 0.4 s. For English and Ukrainian speech only |
| Powerful | Whisper `large-v3-turbo` | 1.6 GB | 3.3 s and the fewest mistakes. Too slow for live captions without an NVIDIA card |

**Fast** brings the captions sooner, but more words change while you read. On a laptop half of the words were on
screen after 0.9 s instead of 1.8 s with Standard, and about 135 words a minute changed instead of 45. With a game running
at the same time it was 1.3 s instead of 3.5 s. It made as many mistakes: 13 % wrong words on average in four talks with both. It takes no topic. For Russian or automatic
detection SubGlass uses Standard instead.

Choose Ukrainian, Polish, Russian or English captions. A topic helps the recogniser with specialist vocabulary. Preview font size and background opacity before starting. The first run downloads missing models. A retry reuses completed files.

Closing the panel keeps SubGlass in the tray. Use the tray icon to reopen it. Choose **Exit** before installing an update. Settings and downloaded models stay in `%LOCALAPPDATA%\SubGlass` even after uninstalling.

The panel and tray show the active shortcuts. If a default is busy, SubGlass tries `Ctrl+Alt+Shift` and then `Win+Alt+Shift` with the same letter. The buttons still work if none is free.

| Hotkey | Action |
| :--- | :--- |
| `Win+Alt+S` | Move or resize the subtitles, and lock them again |
| `Win+Alt+P` | Pause and resume |
| `Win+Alt+H` | Hide and show |

For a portable install, extract the whole CPU or CUDA 12 archive and open `SubGlass.cmd`. It also answers commands in a terminal: `SubGlass.cmd --help` lists them.

## How it works

```mermaid
flowchart LR
    A[CaptureThread<br/>WASAPI loopback] --> B[VadChunkerThread<br/>Silero VAD]
    B --> C[AsrWorkerThread<br/>faster-whisper or Parakeet]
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
| Simulated delay from a spoken word to its place in the subtitles | **1.7–2.4 s** for half of the words on four real talks |
| IT terms recognised in the English transcript | **40 of 42** |
| Wrong words on the same talks | 5 %, 6 %, 7 %, and 24 % |
| Peak memory | 750 MB |
| Tests | 411 on Windows, with 90 % coverage |

Talk and memory figures below come from earlier benchmarks on an Intel i5-12450HX laptop with Whisper `small.en` and opus-mt. Test coverage is from the 0.4.0 Windows test run.

<details>
<summary>Delay, talk by talk</summary>

Words change places in translation, so the n-th part of the speech is matched with the n-th part of the line on screen. The last column shows whole phrases only.

| Talk | Half of the words | Slowest 10 % | Half of the words, before |
| :--- | ---: | ---: | ---: |
| Practical Cache Attacks | 1.7 s | from 2.9 s | 4.3 s |
| Leaving legacy behind | 2.4 s | from 4.7 s | 6.3 s |
| SELECT code_execution | 2.1 s | from 4.1 s | 5.8 s |
| TrustZone is not enough | 2.2 s | from 5.7 s | 4.6 s |

45 seconds of each talk in `benchmarks/messy_speech.py`, which plays the audio against a simulated clock
and the real models. While somebody speaks, SubGlass keeps about 4 of the 12 processor threads busy.

Words could appear about a second sooner, but then many of them change while you read. Other heavy
programs slow SubGlass down: in an earlier check a running game doubled the delay.

</details>

<details>
<summary>Accuracy, talk by talk</summary>

Two-minute excerpts of four conference talks by non-native speakers, compared with human-checked
subtitles (`benchmarks/messy_speech.py`). The last two talks were used only to choose
how much padding to cut off.

| Talk | Wrong words | Terms recognised in English | Lines in Russian, before → now |
| :--- | ---: | ---: | ---: |
| [Practical Cache Attacks](https://media.ccc.de/v/36c3-10884-practical_cache_attacks_from_the_network_and_bad_cat_puns) | 5 % | 18 of 18 | 3 → 0 |
| [Leaving legacy behind](https://media.ccc.de/v/36c3-11172-leaving_legacy_behind) | 7 % | 8 of 8 | 2 → 0 |
| [SELECT code_execution](https://media.ccc.de/v/36c3-10701-select_code_execution_from_using_sqlite) | 6 % | 8 of 9 | 1 → 0 |
| [TrustZone is not enough](https://media.ccc.de/v/34c3-8831-trustzone_is_not_enough) | 24 % | 6 of 7 | 0 → 0 |

</details>

## Limits

- Every minute or two Whisper starts to repeat itself on a phrase. SubGlass notices and recognises the
  phrase again, so that one appears 3 to 5 seconds late.
- A very strong accent together with loud voices around defeats `small.en`: in a synthetic check only
  3 of 16 terms survived.
- Russian and Ukrainian terms are found by the names in the glossary. In 270 machine-translated sentences from talks that
  was 119 of 164 terms in Russian and 81 in Ukrainian. The rest had another name there.
- One phrase is recognised in one language, so an English quote inside a Russian sentence can come out wrong.
- Names and terms outside the glossary can come out wrong, particularly on unfinished phrases.
- The GPU profile, DeepL, and OpenAI are tested with fakes only. There was no NVIDIA card or paid key
  to run them on.

<details>
<summary>Cloud translation (optional)</summary>

```powershell
uv run keyring set SubGlass deepl_api_key
```

Then set `mt_provider = "cloud_deepl"` under `[translation]`. For an OpenAI-compatible service store
`openai_api_key`, choose `cloud_openai`, and set `OPENAI_BASE_URL` and `SUBGLASS_OPENAI_MODEL` if
needed. Cloud translation sends text to the selected provider. Setting `offline_mode = true` under `[runtime]` keeps translation local and requires previously downloaded models.

</details>

<details>
<summary>Models and their licences</summary>

Models are downloaded separately and keep their own licences:

| Model | Used for | Licence |
| :--- | :--- | :--- |
| Whisper `base.en`, `base`, `small.en`, `small`, `large-v3-turbo` | Speech recognition | MIT |
| [Parakeet TDT 0.6B v3 UK](https://huggingface.co/ihnatov-yuri/parakeet-tdt-0.6b-v3-uk) by Yurii Ihnatov, based on [NVIDIA's model](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3), as [int8 ONNX by byte24](https://huggingface.co/byte24/parakeet-tdt-0.6b-v3-uk-int8-sherpa) | Fast speech recognition | CC-BY-4.0 |
| Silero VAD v5 | Speech detection | MIT |
| opus-mt-en-uk | English to Ukrainian | CC-BY-4.0 |
| [quickmt-en-ru](https://huggingface.co/quickmt/quickmt-en-ru) | English to Russian | CC-BY-4.0 |
| NLLB-200 distilled 600M | All other languages | **CC-BY-NC-4.0, non-commercial use only** |

</details>

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [changelog](CHANGELOG.md). To run from source or build the CPU installer on Windows, install [uv](https://docs.astral.sh/uv/getting-started/installation/) and NSIS 3 for the last step.

```powershell
uv sync --extra dev --locked
uv run --no-sync subglass run
$env:SUBGLASS_BUILD_VARIANT = "cpu"
uv run --no-sync pyinstaller packaging/subglass.spec --noconfirm
uv run --no-sync python scripts/build_installer.py --compiler "C:\Program Files (x86)\NSIS\makensis.exe"
```

The code is under the [MIT licence](LICENSE). The demo in `docs/media` is under CC BY 4.0, like the
talk it shows.

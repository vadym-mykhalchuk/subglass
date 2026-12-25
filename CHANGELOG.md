# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.5.0] - 2026-12-26

**[Download SubGlass for Windows 10/11 x64](https://github.com/vadym-mykhalchuk/subglass/releases/download/v0.5.0/SubGlass-Setup.exe)**

«Швидке» розпізнавання точніше чує англійську: у ньому тепер окрема модель лише для цієї мови, а тема розмови допомагає впізнавати ІТ-терміни. Переклад запускається й тоді, коли ім'я користувача Windows написане кирилицею. Закрийте SubGlass у треї та запустіть новий інсталятор: налаштування й моделі залишаться. Якщо ви слухаєте англійську через «Швидке», програма один раз завантажить ще 660 МБ.

Fast recognition hears English better: it now has a model for this language alone, and the speech topic helps it with IT terms. Translation also starts when the name of the Windows account is not in Latin letters. Exit SubGlass from the tray and run the new installer. Your settings and models stay. If you use Fast for English, SubGlass downloads another 660 MB once.

### Changed

- **Fast** listens to English with a model made for English only, Parakeet Unified by NVIDIA. In 100 minutes of English talks
  11.6 % of the words are wrong instead of 13.0 %. Half of the words appear after 0.9 s instead of 1.0, the slowest
  tenth after 2.6 s instead of 2.4, and the processor has 17 % more to do. The model is downloaded once, 660 MB. Ukrainian
  speech keeps its model. If you listen to English only, you can delete `models\parakeet-tdt-0.6b-v3-uk-int8`.
- The glossary recognises 14 more misheard spellings of 8 names: *Qemo* is QEMU, *word IO* is VirtIO, *LEVM* is LLVM. In the
  same talks 379 of 421 terms are found.
- The program folder is tidy: `_internal` holds 87 items instead of 280. Python's standard library is one
  `python314.zip`, as in the embeddable package of python.org. Copies of Windows' own C runtime and parts of testing
  tools are gone. The installer shrinks from 101 to 96 MB.

### Added

- **Speech topic** works with **Fast** too. It helps the terms of the glossary: 366 of 421 instead of 347 in 100 minutes of
  English talks, before the new model came, and costs no time. The topic **General** turns the help off.
- `_internal\THIRD-PARTY.txt` with the licences of Python and every library in the program.
- A code signing policy in [SECURITY.md](SECURITY.md#code-signing-policy).

### Fixed

- Translation did not start when the name of the Windows account has letters outside the Latin alphabet, as in
  `C:\Users\Олена`.

## [0.4.4] - 2026-12-25

**[Download SubGlass for Windows 10/11 x64](https://github.com/vadym-mykhalchuk/subglass/releases/download/v0.4.4/SubGlass-Setup.exe)**

Інсталятор запаковано інакше, щоб антивіруси рідше помилялися: DeepInstinct хибно позначав інсталятор 0.4.3. Сама програма не змінилася. Якщо 0.4.3 уже встановлено, оновлюватися не обов'язково.

The installer is packed differently, so that antiviruses make fewer mistakes: DeepInstinct wrongly flagged the 0.4.3 installer. The program itself is the same. If you already have 0.4.3, you do not need to update.

### Changed

- The installer packs every file on its own. Packed this way, 0.4.2 and 0.4.3 share 99.7 % of their bytes instead of
  0.1 %, so a new version is no longer a completely unknown file to antiviruses. DeepInstinct took the 0.4.3 installer
  for malware, but not the same files packed again with the date of one picture changed.
- The download grows from 94 to 101 MB.

## [0.4.3] - 2026-12-25

**[Download SubGlass for Windows 10/11 x64](https://github.com/vadym-mykhalchuk/subglass/releases/download/v0.4.3/SubGlass-Setup.exe)**

Менше пам'яті та швидший запуск: SubGlass більше не росте в пам'яті під час довгого відео (через 8 хвилин 0,7 ГБ замість 1,5), а субтитри вмикаються майже на секунду раніше. Закрийте SubGlass у треї та запустіть новий інсталятор: налаштування й моделі залишаться.

Less memory and a faster start: SubGlass no longer grows during a long video (0.7 GB instead of 1.5 after 8 minutes), and captions start almost a second sooner. Exit SubGlass from the tray and run the new installer. Your settings and models stay.

### Fixed

- Memory no longer grows while people talk. With the Standard model 8 minutes of a talk took it from 0.7 to 1.5 GB,
  because oneDNN kept prepared code for every new length of phrase. Now it stays at 0.7 GB.
- Choosing another subtitle language frees the translation model of the previous one, 300 to 600 MB.
- SubGlass reconnects after any error of the sound device. Some errors used to stop the captions without a message.
- Captions continue on the processor when the libraries for an NVIDIA card are missing.
- The first Russian or Ukrainian phrase no longer waits 0.7 s for the glossary.
- "Uh-huh" stays whole.
- 19 glossary rules that tell everyday words from terms never acted. Now the V8 engine of a car is not the one that runs
  JavaScript.

### Changed

- The Fast model returns its working memory after every phrase: 1.1 GB instead of 1.4 GB until the next one.
- Captions start 0.8 s sooner, because recognition and translation load at the same time. Loading takes about 200 MB
  more memory for a second.
- The subtitle window needs about half of the processor time while text changes.
- The code is split into smaller files and functions with descriptions. `docs/architecture.md` tells where to look.

## [0.4.2] - 2026-12-24

**[Download SubGlass for Windows 10/11 x64](https://github.com/vadym-mykhalchuk/subglass/releases/download/v0.4.2/SubGlass-Setup.exe)**

Менше хибних тривог антивірусів: SubGlass тепер працює через офіційний `pythonw.exe` із цифровим підписом замість власного непідписаного файлу. Під час першого встановлення можна вибрати папку і ярлики. Закрийте SubGlass у треї та запустіть новий інсталятор: налаштування й моделі залишаться. Якщо SubGlass був закріплений на панелі завдань, закріпіть його ще раз.

Fewer false antivirus alarms: SubGlass now runs in the official, signed `pythonw.exe` instead of an unsigned program file of its own. The first installation lets you choose the folder and the shortcuts. Exit SubGlass from the tray and run the new installer. Your settings and models stay. If you pinned SubGlass to the taskbar, pin it again.

### Changed

- SubGlass starts with the `pythonw.exe` of python.org, signed by the Python Software Foundation, so Task Manager calls it
  Python. Some antiviruses distrust unsigned program files that few people have, and SubGlass used to have two of them.
- Setup lets you choose a new or empty installation folder and select Start menu and desktop shortcuts.
  Updates keep your choices. Launching SubGlass at the end is optional and off by default.
- Local translation and log redaction no longer load the credential library. Cloud translation
  still reads the selected provider's key when needed.

### Removed

- `SubGlassDesktop.exe` and `subglass.exe`. In a portable build open `SubGlass.cmd` instead. It also answers the commands
  `--version`, `doctor` and `models prefetch` in a terminal.

## [0.4.0] - 2026-12-24

**[Download SubGlass for Windows 10/11 x64](https://github.com/vadym-mykhalchuk/subglass/releases/download/v0.4.0/SubGlass-Setup.exe)**

Швидші субтитри й відео трьома мовами: SubGlass розуміє англійську, українську та російську, а силу розпізнавання вибираєте ви. Текст спокійніший, картки термінів можна закріпити. Закрийте SubGlass у треї та запустіть новий інсталятор: налаштування й моделі залишаться.

Faster captions and videos in three languages: SubGlass understands English, Ukrainian and Russian, and you choose how strong the recognition is. The text is calmer, and term cards can be pinned. Exit SubGlass from the tray and run the new installer. Your settings and models stay.

### Added

- **Video language**: English, Russian, Ukrainian or Automatic. Automatic notices when the language changes and follows it.
- Russian and Ukrainian speech is shown as it was said, and its IT terms have the same cards: *кэш* and *кеш* open the card
  of *cache*. Turn **No translation (UKR, RUS)** off to have this speech translated.
- **Speech recognition**: a Light, Standard or Powerful model (150 MB, 490 MB or 1.6 GB). The captions go on while the new
  one downloads, and the old one stays if that fails. Standard is what SubGlass has used so far. Powerful is for computers
  with an NVIDIA card.
- **Fast** recognition for English and Ukrainian speech: NVIDIA's Parakeet in a Ukrainian version, 670 MB. Half of
  the words were on screen after 0.9 s instead of 1.8 s with Standard, and after 1.3 s instead of 3.5 s with a game running
  on the same laptop. It is as accurate, but more words change while you read. Russian and automatic detection keep using Whisper. SubGlass needs no new library for it.

### Changed

- Point at a blue term in the subtitles to open its card. **Move** mode is no longer needed for that, and the mouse still
  clicks through the subtitles.
- Click the card to pin it. A pinned card stays when the subtitles change, and you can drag it anywhere on the screen.
  The next click closes it. Several cards can be pinned at once.
- Russian subtitles from English are faster: half of the words appear within 1.5 s instead of 2.2 s in a check on two
  talks. A smaller model, quickmt-en-ru, translates a line in about 0.1 s instead of 0.5 s and needs less memory.
  SubGlass downloads it once (404 MB). With `offline_mode = true`, run `subglass models prefetch --profile cpu` with a
  connection first.
- Subtitles are calmer to read. An unfinished line shows only the words that two versions in a row agree on, so 4 to 7
  times fewer words change while you read. They appear about a second later than the grey words did.
- Letters are thinner, their dark edge is softer on a dark panel, and new words blend in.
- A swear word is replaced with `…` in lines that SubGlass itself doubts. These are grey and start with `≈`.

### Fixed

- Polish subtitles no longer show `⁇` in place of a dash or a quotation mark.
- "Cash" is read as "cache" in a talk about IT, unless the phrase is about money. Speech recognition often mixes them up.

### Security

- SubGlass runs on Python 3.14.11 instead of 3.12.10. Downloads go through OpenSSL 3.5, because OpenSSL 3.0 no longer
  gets fixes.

## [0.3.0] - 2026-12-23

**[Download SubGlass for Windows 10/11 x64](https://github.com/vadym-mykhalchuk/subglass/releases/download/v0.3.0/SubGlass-Setup.exe)**

Три мови й новий вигляд: українська, російська та англійська у вікні, меню й поясненнях термінів. Закрийте SubGlass у треї та запустіть новий інсталятор: налаштування й моделі залишаться.

Three languages and a new look: Ukrainian, Russian and English in the window, the menus and the definitions. Exit SubGlass from the tray and run the new installer. Your settings and models stay.

### Added

- Three interface languages: Ukrainian, Russian and English. The window, the tray menu and the messages follow the
  language chosen in the top right corner. The installer speaks Russian too.
- The cards of all 2,215 terms are in the language of the subtitles: Ukrainian, Russian or English.
- **Term translations** works in Russian subtitles: `closure (замыкание)`.
- A glossary pack can carry `definition_ru`, `ru_gloss` and `definition_en`.

### Changed

- Subtitles have a dark edge around the letters, so they are readable on a white slide even when the panel is almost
  transparent. Terms are blue, without a box behind them.
- The subtitle panel is lower, without the green dot while everything works. In **Move** mode the corner that resizes
  it is marked.
- The sample caption in the control panel has a term. Click it to see the card with a definition before you start.
- In the control panel the settings share one card, the state has its own colour, and the main button is bright only
  when it starts the captions. The title bar is dark on a computer with the light Windows theme too.

### Fixed

- After the computer slept, SubGlass went through every hour of the sleep as silence. The captions stopped for that
  time, and the log grew by tens of megabytes.
- A narrow control panel showed a bright horizontal scroll bar.
- A card with a definition covered the line above when the term was in the second line of the subtitles.
- While the models loaded, the keyboard focus jumped to **Files and logs**, so Enter opened a folder. A mouse click on
  the sample term left a dotted frame around it.

## [0.2.2] - 2026-12-23

**[Download SubGlass for Windows 10/11 x64](https://github.com/vadym-mykhalchuk/subglass/releases/download/v0.2.2/SubGlass-Setup.exe)**

Великий словник: 2215 ІТ-термінів замість 136. Закрийте SubGlass у треї та запустіть новий інсталятор: налаштування й моделі залишаться.

A much larger glossary: 2,215 IT terms instead of 136. Exit SubGlass from the tray and run the new installer. Your settings and models stay.

### Added

- 2,079 new glossary terms, 2,215 in total. Besides the basics of AI, security, networking, Git and Linux, there are
  advanced ones: CPU internals, compilers, type systems, database engines, consensus, cryptography, exploits, neural
  networks, algorithms, 3D graphics, compression, video codecs and quantum computing.
- Names that speech recognition often mishears are found too: *S-bomb* is SBOM, *risk five* is RISC-V. The spellings come
  from the captions of 784 public talks.
- An abbreviation stays short in the subtitles: *XSS* is no longer spelled out as *cross-site scripting*. The card
  still shows the full name.
- Words with an everyday meaning, such as *cookie*, *kernel* or *socket*, count as terms only next to other IT words. For
  117 of them it is enough that three different IT terms were heard in the last three minutes.

### Changed

- All 136 earlier definitions in the glossary are rewritten, with official documentation and Wikipedia as references. Units
  now say how much they are, and *latency*, *foreign key*, *lock-free* and others are now accurate.
- Pointing at a term opens a card with the term, its Ukrainian name and the definition. It wraps, and it stays on the
  screen when the subtitles are at the top.
- The button and tray item **Definitions** are now **Term translations**, which is what they add. The hint says that
  they work with Ukrainian subtitles only.
- The control panel says how to read a definition.

### Fixed

- With the Ukrainian interface, the status in the subtitle window, loading and error messages and Windows notifications
  were in English.
- The control panel no longer needs scrolling while models download.
- The tray hint changes its language together with the interface.
- A term whose placeholder the translation model damaged showed up as a scrap like *GL1D*. The term is put back.

## [0.2.1] - 2026-12-22

**[Download SubGlass for Windows 10/11 x64](https://github.com/vadym-mykhalchuk/subglass/releases/download/v0.2.1/SubGlass-Setup.exe)**

Оновлення безпеки. Закрийте SubGlass у треї та запустіть новий інсталятор: налаштування й моделі залишаться.

A security update. Exit SubGlass from the tray and run the new installer. Your settings and models stay.

### Security

- Every release file has a signed record that GitHub built it from this repository. See [SECURITY.md](https://github.com/vadym-mykhalchuk/subglass/blob/main/SECURITY.md)
  for how to check a download and for everything the program does on your computer.
- Statistics built into the ONNX Runtime library are switched off.
- A glossary definition is shown as plain text. Markup in a pack from somebody else could make Windows load a picture
  from their server.
- The key for an OpenAI-compatible service is sent only over HTTPS or to your own computer.
- An upgrade removes the libraries of the older version, and uninstalling leaves nothing in the program folder.
- Release builds use only hash-checked libraries and build steps pinned to exact commits.

### Fixed

- With an NVIDIA card the first screen left out the size of the GPU model.
- `SubGlassDesktop.exe` carried the file name of `subglass.exe` in its details, which antiviruses can find suspicious.

## [0.2.0] - 2026-12-22

**[Download SubGlass for Windows 10/11 x64](https://github.com/vadym-mykhalchuk/subglass/releases/download/v0.2.0/SubGlass-Setup.exe)**

Запустіть `SubGlass-Setup.exe` і натисніть **Увімкнути субтитри**. Програма завантажить лише відсутні моделі. Для першого перекладу з англійської українською на CPU потрібно близько 797 МБ.

Open the installer and choose **English → Start captions**. The installer runs under your Windows account and adds desktop and Start menu shortcuts. Exit a running copy from the tray before upgrading. This release is unsigned.

### Desktop

- Preview the captions, adjust text size and background opacity, pick a language and select a conversation topic.
- See model download progress and retry interruptions from the same window. Keep your settings and cached models across upgrades.
- If Windows reserves a shortcut such as `Win+Alt+H`, SubGlass tries alternatives and displays the active binding. Panel and tray controls remain available.
- Skip stale previews on busy CPUs, prioritise completed phrases and preserve more technical terms and numeric values.
- Run `subglass.exe doctor` to check the desktop bundle or `subglass.exe doctor --models` to check the local English-to-Ukrainian CPU models.

The installer uses the CPU build. Portable CPU and CUDA 12 archives are also available. The CUDA path has packaging checks only. See `SHA256SUMS.txt` for the download hashes.

### Added

- Provisional captions while the speaker is still talking. Grey words may still change, white ones are confirmed
- Clean-up of live speech: "um", "uh", false starts, and repeated words are left out
- `≈` and a grey colour on a line the recogniser itself doubts
- Subtitles can be hidden from screenshots and screen sharing
- `benchmarks/messy_speech.py`, which compares subtitles of real talks with human ones
- Terms *cache hit*, *cache miss*, and *cache line*

### Changed

- Recognition on a CPU takes 0.4 to 0.7 s instead of 1.5 s, because most of the padding is cut off
- Subtitles are aligned to the left, so that a growing line stays still
- Unfinished phrases are translated locally even when a cloud translator is chosen
- The dark panel is only as tall as the text, except while you move the window
- A definition is shown above the sentence, in a larger font
- Opening the program twice no longer starts a second copy without hotkeys
- A sentence ends after 480 ms of silence instead of 320 ms, so a speaker who stops to think is not
  cut into pieces. An existing `config.toml` keeps its old `hangover_ms`

### Fixed

- No empty terminal window stays open next to the subtitles when Windows Terminal is the default terminal
- The definition of a term no longer disappears when the mouse moves while it is opening
- Windows COM is no longer shut down at exit while Qt still uses it, which crashed the test run
- The definition of a term no longer slips behind the subtitles after two seconds
- The window no longer moves by one pixel with every restart
- Unfinished sentences are no longer translated into Russian instead of Ukrainian
- A misheard phrase no longer returns in the following lines
- A sentence that Whisper gives up on is recognised once more without the context
- "Thanks for watching!" that Whisper invents over music is removed

## [0.1.0] - 2026-12-22

First working version.

### Added

- Capture of system audio through WASAPI loopback, with recovery when the device changes
- Utterance splitting with Silero VAD v5 that does not cut words
- Speech recognition with faster-whisper, on the GPU or the CPU, with automatic fallback
- Glossary of 120 IT terms that stay in English, three lock modes, context rules, hot reload
- Local translation with opus-mt and NLLB; optional DeepL and OpenAI-compatible translators
- Click-through overlay with an interactive mode, definitions on hover, global hotkeys and a tray
- `subglass models prefetch` with pinned revisions and SHA-256 checks
- Latency benchmark, soak test, and Windows builds with and without CUDA

### Known limits

- The GPU profile and the cloud translators are covered by tests with fakes only
- Short sentences on a CPU take about 1.5 s to recognise, above the 0.9 s target

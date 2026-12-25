# Architecture

SubGlass is one Python process with five threads that talk only through bounded queues.

```mermaid
flowchart LR
    A[CaptureThread<br/>WASAPI loopback, resampling] -->|audio_queue 100| B[VadChunkerThread<br/>Silero VAD, utterances]
    B -->|vad_queue 16| C[AsrWorkerThread<br/>faster-whisper or Parakeet, stabilizer]
    C -->|transcript_queue 32| D[TranslationGlossaryThread<br/>lock terms, translate, restore]
    D -->|render_queue 32| E[Main thread<br/>PyQt6 overlay, tray, hotkeys]
```

| Package | Responsibility |
| :--- | :--- |
| `contracts` | Frozen payload dataclasses that cross thread boundaries |
| `config` | `config.toml` schema, quarantine of broken files, API keys, model downloads |
| `audio` | Loopback capture in a COM multithreaded apartment, device changes, 16 kHz resampling |
| `vad` | Cuts 32 ms frames into utterances without splitting words |
| `asr` | Speech recognition, removal of fillers and repeats, hallucination guard |
| `glossary` | Finds terms, replaces them with sentinels, puts them back |
| `mt` | Local and cloud translators behind one protocol, circuit breaker |
| `pipeline` | Loads and connects the models. Queues, worker threads, pause, shutdown |
| `ui` | Overlay window, term cards, panel, tray, global hotkeys, Win32 styles |

## Where to look

Start with `app.py` and `pipeline/orchestrator.py`: the comment at the top of each tells how sound becomes a subtitle.

| Question | File |
| :--- | :--- |
| What does a button, a hotkey or the tray do? | `app.py` |
| Which models are loaded, and when? | `pipeline/factory.py` |
| What runs in which thread? | `pipeline/orchestrator.py` |
| What is dropped when a thread is behind? | `pipeline/queues.py` |
| Where does a phrase end? | `vad/chunker.py` |
| Why did a phrase not appear? | `asr/stabilizer.py` |
| Why is a word a term here and not there? | `glossary/matcher.py` |
| How does a term survive translation? | `mt/service.py`, `glossary/restorer.py` |
| Why does a draft show only some of its words? | `ui/overlay_state.py` |
| How are the subtitles drawn? | `ui/overlay_window.py`, the cards in `ui/card.py` |
| What does the panel say in every state? | `ui/panel_text.py`, the widgets in `ui/panel.py` |
| Where do the models come from? | `config/models_store.py`, `config/download.py` |

## What keeps it live

- **A producer never waits.** A full audio queue drops its oldest frame. The VAD queue drops partial
  hypotheses before finished sentences, and stops accepting partials above 8 items until it is back
  to 4.
- **Revisions only grow.** Every payload carries `(utterance_id, revision)`. A late partial can never
  overwrite a newer subtitle.
- **Silence still has a clock.** WASAPI loopback sends nothing while nothing plays, so the capture
  thread injects silent frames after 40 ms and a sentence can end.

## What happens when something breaks

| Failure | Reaction | Health event |
| :--- | :--- | :--- |
| Headphones plugged in, device removed | Reopen the new default device, badge `reconnecting` | `DEVICE_HOTSWAP` |
| CUDA out of memory or missing DLL | Reload the CPU model once, badge `degraded` | `VRAM_PRESSURE_DEGRADE` |
| Three cloud translation failures in 30 s | Translate locally for 60 s, then probe the cloud | `MT_PROVIDER_FALLBACK` |
| The translator loses a protected term | Put the term back, or append it as `[term]` | `SENTINEL_RESTORE_FALLBACK` |
| Models missing while offline | Overlay shows the folder and the prefetch command | `MODEL_MISSING_OFFLINE` |
| Broken `config.toml` | Rename it to `config.toml.corrupt.<time>`, start with defaults | `CONFIG_QUARANTINED` |

## Privacy

Audio stays in memory. Transcripts are written to the log only with
`[observability] log_transcripts = true`. Text leaves the computer only when a cloud translator is
selected. API keys live in Windows Credential Manager, never in `config.toml`.

## Decisions worth knowing

- **480 ms of silence ends a sentence**, not 320 ms as planned at first. On hesitant speech this
  gave 14 lines instead of 48. The words do not wait for it: a partial goes out after 160 ms.
- **On a CPU Whisper gets the phrase plus 4 s of padding, at least 10 s, instead of 30 s.** That takes
  0.4 to 0.7 s instead of 1.5 s. With 2 s, or a window of 8 s, a strong accent gave 26 % wrong words
  instead of 23 %. A phrase that still collapses is recognised again with the full window.
- **The language comes from the sound that Whisper has already encoded**, so it costs 13 to 33 ms and no second pass.
  It changes when the best of English, Russian and Ukrainian reaches 0.8: every wrong guess in a check on three languages
  stayed below that. The start of a Ukrainian phrase often passes for Russian, so only a finished phrase switches between
  these two. The phrase is then recognised again without the old prompt.
- **Parakeet runs on ONNX Runtime, which Silero VAD already needs.** The usual runner, sherpa-onnx, would bring a second
  copy of that library. Computing the sound picture and choosing the words takes about 60 lines here. On 37 phrases in
  three languages both gave the same text for 31, and the other six differed in a word or two.
- **The threads of Parakeet sleep between phrases** instead of spinning, which took three times as much processor time
  and was no faster.
- **English and Ukrainian have a Parakeet each.** The one for English makes fewer mistakes, but knows no other language.
  To the user both are **Fast**, and only the one in use is downloaded.
- **Parakeet is offered for English and Ukrainian only.** The Ukrainian one mixes Ukrainian words into Russian speech
  and cannot be told the language. In 18 Russian sentences read by a synthetic voice it caught 13 of 36 IT terms,
  Whisper `small` 21. For other languages SubGlass goes back to Whisper by itself.
- **Parakeet gets the topic as terms, not as a prompt.** Once it has begun to write a term of the glossary, the next piece
  of that term gains 3 points before the best piece is chosen, so *unicornel* becomes *unikernel*. Silence stays silence and
  no term begins by itself: a word with a wrong first piece stays wrong. That is why Russian speech gains almost nothing.
  Terms with a `required_context` get no help, because people say them outside IT too.
- **Russian and Ukrainian speech is not translated unless asked.** The terms are found by `ru_gloss` and `uk_gloss` in any
  case ending, with *э* and *е* as one letter. Names that people also say outside IT (*задержка*, *откат*) wait for an IT
  talk, like English words with a `required_context`.
- **A new model is downloaded before the old one stops**, then the old one is freed before the new one loads: two at once
  do not fit in the memory of a laptop. Settings reach `config.toml` only after the new pipeline runs.
- **An unfinished line shows only the words that two versions in a row agree on.** New words used to
  appear at once, in grey. That was about a second faster, but 69 to 283 words a minute changed under
  the reader's eyes in two talks. Now 10 to 60 do.
- **Partials are always translated locally.** A cloud service would bill every version.
- **Only confident lines become context for the next one.** With every line in the prompt one
  misheard phrase kept coming back. With none, Whisper lost an 11-second sentence of a real talk.
- **Russian words are forbidden while decoding Ukrainian.** opus-mt slips into Russian on unfinished
  sentences: 19 of 112 collected lines. Suppressing the words costs no measurable time.
- **No matching of terms by sound.** It recovered *Kubernetes* from "Cuba or Nets", and also found
  *deadlock* in "the talk".
- **opus-mt for English to Ukrainian, quickmt for English to Russian, NLLB for the rest.** On twelve
  lines recognised from a real conference talk, opus-mt read more naturally than NLLB and took 115 ms
  (median) against 659 ms. On 100 versions of lines from two talks quickmt took about 90 ms against
  530 ms, and half of the words were on screen after 1.5 s instead of 2.2 s. In one blind pass over
  60 sentences it read better in 24, worse in 17.
- **quickmt may not repeat itself on a few words.** It turned "the cache." into "cache, cache.". In
  sentences of up to 12 tokens the same three tokens may not come twice. Longer ones do not need it.
- **Short sentinels for opus-mt and quickmt.** opus-mt damaged 7 of 27 `GLOSS00` tokens and none of
  27 `GL0` tokens, quickmt 4 of 82 and none of 82, so the adapter renames them on the way in and out.
- **No packed matrices in CTranslate2.** `CT2_PACKED_GEMM=0` cut committed memory of Whisper plus
  NLLB from 4.8 GB to 1.5 GB. See `src/subglass/__init__.py`.
- **oneDNN remembers nothing between phrases**: `ONEDNN_PRIMITIVE_CACHE_CAPACITY=0`. This library multiplies matrices for
  CTranslate2 and keeps prepared code for every length of phrase. No two phrases are alike, so in 8 minutes of a talk
  Whisper grew from 0.7 to 1.5 GB. Now it stays at 0.7 GB and is not slower. `tests/unit/test_memory.py` watches this.
- **Parakeet returns its working memory after every finished phrase.** ONNX Runtime would keep what the longest phrase
  needed, about 180 MB more. Returning it after every draft as well cost a fifth more processor time.
- **Recognition and translation load side by side**, after all downloads, which go one by one. That and a later import of
  the download code make the start 0.8 s shorter. In return loading needs about 200 MB more for a second.
- **New text is drawn once and blends in as a picture.** Drawing all its letters for every step of the blend took twice as
  much processor time.
- **Interactive mode takes focus.** It removes `WS_EX_NOACTIVATE`, so that dragging works.

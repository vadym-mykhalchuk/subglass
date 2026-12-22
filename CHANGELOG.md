# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.1.0] - 2026-12-22

First working version: tasks T01-T11 of the [task breakdown](docs/spec/TASK_BREAKDOWN.md).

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

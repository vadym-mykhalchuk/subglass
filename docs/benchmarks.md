# Benchmarks

Measured on 24 December 2026 with SubGlass 0.4.2 on a laptop with an Intel i5-12450HX, without an NVIDIA card
and with a browser open. The input is four conference talks by non-native English speakers, compared with
human-checked subtitles. **Standard** is Whisper `small.en`, **Fast** is Parakeet TDT 0.6B v3.

| Talk | Starts at |
| :--- | ---: |
| [Practical Cache Attacks](https://media.ccc.de/v/36c3-10884-practical_cache_attacks_from_the_network_and_bad_cat_puns) | 16 s |
| [Leaving legacy behind](https://media.ccc.de/v/36c3-11172-leaving_legacy_behind) | 390 s |
| [SELECT code_execution](https://media.ccc.de/v/36c3-10701-select_code_execution_from_using_sqlite) | 330 s |
| [TrustZone is not enough](https://media.ccc.de/v/34c3-8831-trustzone_is_not_enough) | 630 s |

## Delay

Seconds from a spoken word to its place in the Ukrainian subtitles, in the first 45 seconds of each excerpt.

| Talk | Standard, half of the words | Standard, slowest 10 % | Fast, half of the words | Fast, slowest 10 % |
| :--- | ---: | ---: | ---: | ---: |
| Practical Cache Attacks | 1.7 | 2.9 | 1.1 | 2.2 |
| Leaving legacy behind | 2.2 | 4.6 | 1.1 | 1.8 |
| SELECT code_execution | 2.0 | 3.9 | 1.0 | 2.4 |
| TrustZone is not enough | 2.2 | 5.2 | 0.8 | 2.0 |

- The audio is played against a simulated clock and the real models. Drawing on the screen is not included.
- Words change places in translation, so the n-th part of the speech is matched with the n-th part of the line on screen.
- Standard and Fast ran one after the other, talk by talk. The delay depends on what else the computer does: an earlier run
  of Standard on the same day gave 2.2–2.8 s for half of the words.
- In a check of 0.4.0 with a game running, half of the words took 3.5 s with Standard and 1.3 s with Fast.

## Accuracy

Two minutes of each talk, whole phrases.

| Talk | Standard, wrong words | Standard, terms | Fast, wrong words | Fast, terms |
| :--- | ---: | ---: | ---: | ---: |
| Practical Cache Attacks | 6 % | 18 of 18 | 7 % | 17 of 18 |
| Leaving legacy behind | 10 % | 8 of 8 | 9 % | 8 of 8 |
| SELECT code_execution | 7 % | 8 of 9 | 7 % | 8 of 9 |
| TrustZone is not enough | 25 % | 6 of 7 | 34 % | 6 of 7 |

- "Terms" are the glossary terms in the human-checked English subtitles that SubGlass recognised in speech.
- Missed terms: Standard *plaintext*, *arithmetic logic unit*. Fast *cache*, *plaintext*, *arithmetic logic unit*.
- Terms that the human-checked subtitles do not have there: Standard *SQLite* ×4, *interpreter*. Fast *SQLite* ×4, *interpreter*.
- No Ukrainian line came out in Russian.
- The last two talks were also used to choose how much padding Whisper gets, so they are not independent.

## Memory and load

Measured on 25 December 2026 on the same laptop, 0.4.2 against the code after it.

| What was measured | 0.4.2 | After 0.4.2 |
| :--- | ---: | ---: |
| Memory with Standard, at the start and after 8 minutes of a talk | 0.7 and 1.5 GB | 0.7 and 0.7 GB |
| Memory with Fast, between phrases and in a long one | 1.4 and 1.4 GB | 1.1 and 1.3 GB |
| Highest memory while loading, Standard and Fast | 1.0 and 1.1 GB | 1.2 and 1.3 GB |
| Start with the files already in the disk cache, Standard and Fast | 3.2 and 3.7 s | 2.4 and 2.8 s |
| Processor time of the subtitle window, share of one core | 9 % | 5 % |

- Memory is the working set of the measuring process with recognition, English to Russian translation and the glossary,
  without the window. The talk is Leaving legacy behind, from the second minute, with about 100 drafts a minute.
- The recognised text of these 8 minutes is the same, and so is the time per phrase.
- The window got a new draft every half a second. Each one blends in, and 0.4.2 drew all letters for every step of that.

## Known weak spots

- Every minute or two Whisper starts to repeat itself on a phrase. SubGlass notices and recognises the phrase again,
  so that one appears 3 to 5 seconds late.
- A very strong accent together with loud voices around defeats `small.en`: in a synthetic check only 3 of 16 terms survived.
- Fast changes words on screen about three times as often as Standard: about 135 against 45 a minute in a check of 0.4.0.

## Repeat it

Put pairs such as `talk-a.opus` and `talk-a.srt` into one folder. The recordings are not in this repository.

```powershell
uv run python benchmarks/messy_speech.py talks --start talk-a=16 --seconds 45
uv run python benchmarks/messy_speech.py talks --start talk-a=16 --seconds 45 --fast --cadence 256
uv run python benchmarks/messy_speech.py talks --start talk-a=16 --seconds 120 --cadence 0
```

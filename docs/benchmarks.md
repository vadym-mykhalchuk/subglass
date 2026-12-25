# Benchmarks

Measured on 24 December 2026 with SubGlass 0.4.2 on a laptop with an Intel i5-12450HX, without an NVIDIA card
and with a browser open. The input is four conference talks by non-native English speakers, compared with
human-checked subtitles. **Standard** is Whisper `small.en`, **Fast** is Parakeet TDT 0.6B v3, which
[a model for English](#a-model-for-english) has replaced since.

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

## Help for terms

Measured on 25 December 2026 with the version after 0.4.4 on the same laptop. **Fast** with the topic **General**, which gives
no help, and with **Software**, which knows the whole glossary.

| Talk | Minutes | Terms, no help | Terms, with help |
| :--- | ---: | ---: | ---: |
| TrustZone is not enough | 21 | 35 of 53 | 38 of 53 |
| SELECT code_execution | 37 | 121 of 133 | 126 of 133 |
| Leaving legacy behind | 42 | 191 of 235 | 202 of 235 |
| **Together** | **100** | **347 of 421** | **366 of 421** |

- The strength of the help was chosen on ten other minutes of these talks and three of Practical Cache Attacks: 0, 1, 2, 3,
  4 and 6 points gave 132, 134, 137, 138, 140 and 138 of 153 terms. With 6 points ordinary words began to break.
- Wrong words: 13.6 % without the help and 13.4 % with it. Terms that nobody said: 63 and 65. Time per phrase: the same.
- The help also spoils a few rare names: *HVTE* became *HBTE*, *Docker for Windows* became *DockerfWindows*.
- Two minutes of real Russian and Ukrainian speech gave 15 terms either way. 18 Russian sentences read by a synthetic voice
  gave 12 and 13 of 36.

## A model for English

Measured on 25 December 2026 with the version after 0.4.4 on the same laptop, with the topic **Software**. **Fast** used to
listen to English with Parakeet TDT 0.6B v3, a model for 25 languages. Now it takes Parakeet Unified 0.6B, which knows only
English. The glossary also got 14 spellings that recognition makes out of 8 names, such as *Qemo* and *word IO*.

| Talk | Minutes | Wrong words, before | Wrong words, now | Terms, before | Terms, now |
| :--- | ---: | ---: | ---: | ---: | ---: |
| TrustZone is not enough | 21 | 25.5 % | 22.8 % | 38 of 53 | 42 of 53 |
| SELECT code_execution | 37 | 8.1 % | 7.6 % | 126 of 133 | 128 of 133 |
| Leaving legacy behind | 42 | 12.0 % | 10.4 % | 202 of 235 | 209 of 235 |
| [Messenger Hacking](https://media.ccc.de/v/36c3-10497-messenger_hacking_remotely_compromising_an_iphone_through_imessage), new | 62 | 10.5 % | 9.3 % | 140 of 149 | 147 of 149 |
| [Inside the AMD Microcode ROM](https://media.ccc.de/v/35c3-9614-inside_the_amd_microcode_rom), new | 37 | 13.2 % | 11.5 % | 174 of 224 | 179 of 224 |

| What was measured | Before | Now |
| :--- | ---: | ---: |
| Delay in the subtitles, half of the words | 1.0 s | 0.9 s |
| Delay in the subtitles, slowest 10 % | 2.4 s | 2.6 s |
| Processor time | 3.3 cores | 3.9 cores |
| Memory between phrases | 1.1 GB | 1.1 GB |

- The spellings were collected from the first three talks, so only the two new ones are independent. There the spellings
  changed nothing: 10 of the 13 terms gained in the first three talks come from them, none of the 12 in the new ones.
- Terms that the subtitles do not have there: 37 before and now in the first three talks, 14 and 22 in the new ones. The six
  added in Messenger Hacking were really said, and the subtitles have them misspelled. *Angry OS* did become *Angular*.
- Words and terms are counted over the whole text of an excerpt here and line by line in the section above, so the
  percentages differ a little. About half of the wrong words are words that the subtitles leave out, such as *so* and *okay*.
- The delay is the median of three talks, two minutes each, played twice.
- Ukrainian and Russian speech gave the same text as before in all 366 phrases and drafts of three recordings.
- Tried and left out: Parakeet TDT 0.6B v2 (355 of 421 terms, 12.4 % wrong words), several versions of a phrase at once (no
  more terms, 0.2 s slower) and replacing words that sound like a term (2 terms found, 12 made up).

## Memory and load

Measured on 25 December 2026 on the same laptop.

| What was measured | 0.4.2 | 0.4.3 |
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

# Writing a glossary pack

A pack is a JSON file with terms that must stay in English. Put yours into
`%LOCALAPPDATA%\SubGlass\` and list it in `config.toml` after the built-in one:

```toml
[glossary]
packs = ["assets/glossaries/en_it_core.json", "my_terms.json"]
lock_mode = "exact"
```

Saved changes are picked up without a restart. A file with a mistake is ignored until it is fixed.
An entry with the same `term_id` as an earlier pack replaces that entry.

```json
{
  "pack_id": "my_terms",
  "version": "1.0.0",
  "entries": [
    {
      "term_id": "term_sidecar",
      "canonical_term": "sidecar",
      "aliases": ["sidecars"],
      "category": "infrastructure",
      "definition_short": "Допоміжний контейнер поруч з основним.",
      "uk_gloss": "допоміжний контейнер",
      "definition_en": "A helper container next to the main one.",
      "required_context": ["\\bcontainers?\\b", "\\bpods?\\b", "\\bkubernetes\\b"]
    }
  ]
}
```

| Field | Meaning |
| :--- | :--- |
| `term_id` | Unique id, also the key for overriding |
| `canonical_term` | The spelling shown in `exact` mode |
| `aliases` | Plurals and other spellings of the same term. Subtitles show `canonical_term`, so a related but different term needs its own entry. Only an abbreviation of a longer name (*XSS*) stays as it was said |
| `definition_short` | Explanation in the card that opens when you point at the term. One or two sentences, up to about 125 characters, so that it can be read while the video goes on |
| `uk_gloss` | Ukrainian name: the title of the card, and the text in brackets in `bilingual_gloss` mode |
| `definition_ru`, `ru_gloss`, `definition_en` | The same for Russian and English subtitles. All optional: without them the card shows `definition_short`, and Russian subtitles have no brackets |
| `uk_gloss`, `ru_gloss` | Also the names by which the term is found in Ukrainian and Russian speech, in any case ending. A name with a comma or a slash is not searched for. A term with `required_context` counts there only while the talk is about IT |
| `lock_mode` | Overrides the global mode for this term |
| `target_aliases` | Translations to replace when the translator loses the term |
| `negative_context` | Regular expressions that forbid locking: a phrase with the term (`road closure`) or a word up to three words away (`car` near *V8 engine*) |
| `required_context` | At least one must match in the same clause (`promise` near `async`) |
| `it_talk_is_enough` | `true` lifts `required_context` while the talk is about IT: three different terms were heard in the last three minutes. Leave it out for words that keep their everyday meaning there (*promise*, *temperature*) |

| Lock mode | "Closures work" becomes |
| :--- | :--- |
| `exact` | `closure` |
| `preserve_plural_case` | `closures` |
| `bilingual_gloss` | `closure (замикання)` |

The regular expressions run on every phrase, and a badly written one can freeze the translation, so use packs only from
people you trust.

Tips: matching ignores case and never cuts into a longer word. The longest term wins. Give an
everyday word such as `pod` or `rust` a `required_context`, or it will be locked in ordinary speech.

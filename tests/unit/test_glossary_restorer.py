import pytest

from subglass.config.loader import asset_path
from subglass.contracts.models import LockMode, PipelineHealthEvent, SentinelStyle
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.glossary.matcher import GlossaryMatcher
from subglass.glossary.restorer import restore

ENTRIES = LocalJsonGlossaryRepository([asset_path("assets/glossaries/en_it_core.json")]).entries()
MATCHER = GlossaryMatcher(ENTRIES)
CLOSURE = "A closure captures variables from its lexical scope."
DEADLOCK = "Two threads entered a deadlock waiting on mutexes."


def run(
    source: str,
    translated: str,
    mode: LockMode = "exact",
    style: SentinelStyle = "nmt_token",
    lang: str = "uk",
    health: list[PipelineHealthEvent] | None = None,
) -> str:
    _, matches = MATCHER.protect(source, mode, style)
    events = [] if health is None else health
    text = restore(translated, matches, ENTRIES, style, lang, events.append)
    assert "gloss" not in text.lower() and "<keep" not in text and "глосс" not in text.lower()
    return text


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("exact", "closure захоплює змінні зі своєї лексичної області видимості."),
        (
            "bilingual_gloss",
            "closure (замикання) захоплює змінні зі своєї лексичної області видимості.",
        ),
    ],
)
def test_closure_example(mode: LockMode, expected: str) -> None:
    translated = "GLOSS00 захоплює змінні зі своєї лексичної області видимості."
    assert run(CLOSURE, translated, mode) == expected


def test_deadlock_example() -> None:
    translated = "Два потоки потрапили у GLOSS00, очікуючи на GLOSS01."
    expected = "Два потоки потрапили у deadlock, очікуючи на mutexes."
    assert run(DEADLOCK, translated, "preserve_plural_case") == expected


def test_sharding_example() -> None:
    source = "Horizontal sharding distributes database writes across nodes."
    translated = "Горизонтальний GLOSS00 розподіляє записи бази даних між вузлами."
    expected = "Горизонтальний sharding розподіляє записи бази даних між вузлами."
    assert run(source, translated) == expected


@pytest.mark.parametrize(
    "mutated",
    [
        "gloss 00",
        "Gloss_0",
        "GL0SS_0",
        "GLOSS-0",
        "GLOSS00ом",
        "ГЛОСС00",
        "Глос 00",
        "GLOSS 0",
        "GL0D",
        "PGL0",
        "GGL0",
    ],
)
def test_mutated_sentinels_are_repaired(mutated: str) -> None:
    health: list[PipelineHealthEvent] = []
    assert run(CLOSURE, f"Це {mutated} працює.", health=health) == "Це closure працює."
    assert health == []


@pytest.mark.parametrize(
    ("translated", "expected"),
    [
        ("Замикання захоплює змінні.", "closure захоплює змінні."),
        ("Воно захоплює змінні.", "Воно захоплює змінні. [closure]"),
        ("Це GLOSS07 захоплює змінні.", "Це захоплює змінні. [closure]"),
        ("", "[closure]"),
    ],
)
def test_dropped_sentinels(translated: str, expected: str) -> None:
    health: list[PipelineHealthEvent] = []
    assert run(CLOSURE, translated, health=health) == expected
    assert [e.code for e in health] == ["SENTINEL_RESTORE_FALLBACK"]
    assert "closure" not in health[0].message


def test_swapped_and_repeated_sentinels() -> None:
    assert (
        run(DEADLOCK, "GLOSS01 чекає на GLOSS00 і GLOSS00") == "mutex чекає на deadlock і deadlock"
    )


def test_ten_terms_do_not_clash() -> None:
    source = "Docker Kubernetes Git GitHub SQL JSON YAML CORS OAuth JWT Redis"
    protected, matches = MATCHER.protect(source, "exact", "nmt_token")
    assert len(matches) == 11
    assert run(source, protected) == source


@pytest.mark.parametrize(
    "tag",
    ['<keep id="0">closure</keep>', "<keep id='0'>замикання</keep>", "<KEEP id = 0 >x</keep>"],
)
def test_xml_sentinels(tag: str) -> None:
    source = "a closure where x < y"
    text = run(source, f"це {tag}, де x &lt; y", style="xml_keep")
    assert text == "це closure, де x < y"


def test_damaged_xml_tag_is_removed() -> None:
    text = run("a closure", 'це <keep id="0">замикання', style="xml_keep")
    assert text == "це closure"


def test_gloss_follows_the_subtitle_language() -> None:
    russian = run(CLOSURE, "GLOSS00 работает", "bilingual_gloss", lang="ru")
    assert russian == "closure (замыкание) работает"
    assert run(CLOSURE, "GLOSS00 działa", "bilingual_gloss", lang="pl") == "closure działa"


def test_abbreviation_stays_as_it_was_said() -> None:
    assert run("an XSS bug", "вада GLOSS00") == "вада XSS"
    assert run("two VMs", "дві GLOSS00", "bilingual_gloss") == "дві VM (віртуальна машина)"
    assert run("cross-site scripting", "GLOSS00") == "cross-site scripting"
    assert run("C plus plus", "мова GLOSS00") == "мова C++"


def test_sentence_case_is_normalised_but_real_case_is_kept() -> None:
    assert run("Closures work", "GLOSS00 працюють", "preserve_plural_case") == "closures працюють"
    assert run("a DEADLOCK", "це GLOSS00", "preserve_plural_case") == "це DEADLOCK"

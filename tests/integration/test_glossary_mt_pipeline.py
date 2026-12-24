import pytest

from subglass.config.loader import asset_path
from subglass.contracts.models import LockMode, PipelineHealthEvent, SentinelStyle
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.mt.base import IdentityTranslationProvider
from subglass.mt.circuit_breaker import CircuitBreakerTranslationProvider
from subglass.mt.service import GlossaryTranslationService
from tests.conftest import transcript

pytestmark = pytest.mark.integration

PHRASES = {
    "A GLOSS00 captures variables from its lexical scope.": (
        "GLOSS00 захоплює змінні зі своєї лексичної області видимості."
    ),
    "Two threads entered a GLOSS00 waiting on GLOSS01.": (
        "Два потоки потрапили у GLOSS00, очікуючи на GLOSS01."
    ),
    "Horizontal GLOSS00 distributes database writes across nodes.": (
        "Горизонтальний GLOSS00 розподіляє записи бази даних між вузлами."
    ),
}


class PhraseBook:
    provider_id = "mock"
    sentinel_style: SentinelStyle = "nmt_token"

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        return PHRASES[text]


def service(provider: object, mode: LockMode = "exact", **options: object):
    repository = LocalJsonGlossaryRepository([asset_path("assets/glossaries/en_it_core.json")])
    return GlossaryTranslationService(repository, provider, "uk", mode, **options)  # type: ignore


@pytest.mark.parametrize(
    ("mode", "text", "expected"),
    [
        (
            "exact",
            "A closure captures variables from its lexical scope.",
            "closure захоплює змінні зі своєї лексичної області видимості.",
        ),
        (
            "bilingual_gloss",
            "A closure captures variables from its lexical scope.",
            "closure (замикання) захоплює змінні зі своєї лексичної області видимості.",
        ),
        (
            "preserve_plural_case",
            "Two threads entered a deadlock waiting on mutexes.",
            "Два потоки потрапили у deadlock, очікуючи на mutexes.",
        ),
        (
            "exact",
            "Horizontal sharding distributes database writes across nodes.",
            "Горизонтальний sharding розподіляє записи бази даних між вузлами.",
        ),
    ],
)
def test_worked_examples(mode: LockMode, text: str, expected: str) -> None:
    health: list[PipelineHealthEvent] = []
    result = service(PhraseBook(), mode, health_callback=health.append).translate(transcript(text))
    assert result.translated_text == expected
    assert result.source_text == text
    assert result.locked_terms and result.provider_id == "mock"
    assert result.mt_latency_ms > 0
    assert result.end_to_end_latency_ms > 0
    assert health == []


def test_identity_keeps_badges_and_costs_nothing() -> None:
    text = "Closures & deadlocks"
    result = service(IdentityTranslationProvider(), "bilingual_gloss").translate(transcript(text))
    assert result.translated_text == text
    assert result.mt_latency_ms == 0.0
    assert [m.term_id for m in result.locked_terms] == ["term_closure", "term_deadlock"]


def test_cloud_outage_still_locks_terms() -> None:
    class Down:
        provider_id = "cloud"
        sentinel_style: SentinelStyle = "xml_keep"

        def translate(self, *_: str) -> str:
            raise ConnectionError

    breaker = CircuitBreakerTranslationProvider(Down(), PhraseBook())
    text = "Horizontal sharding distributes database writes across nodes."
    service(breaker).translate(transcript(text, is_final=False))
    assert not breaker._failures  # unfinished versions stay on this computer
    result = service(breaker).translate(transcript(text))
    assert result.translated_text.startswith("Горизонтальний sharding")
    assert result.provider_id == "mock"


KERNEL = "Let me try it in the kernel."


def terms(glossary: GlossaryTranslationService, text: str, at_s: int, **overrides: object):
    result = glossary.translate(transcript(text, segment_end_ms=at_s * 1000, **overrides))
    return [match.canonical_term for match in result.locked_terms]


def test_it_talk_unlocks_words_with_an_everyday_meaning() -> None:
    glossary = service(IdentityTranslationProvider())
    assert terms(glossary, KERNEL, 0) == []
    terms(glossary, "Docker and Kubernetes.", 10)
    assert terms(glossary, KERNEL, 20) == []
    terms(glossary, "Then the compiler.", 30)
    assert terms(glossary, KERNEL, 40) == ["kernel"]
    assert terms(glossary, "She got a popcorn kernel in her teeth.", 50) == []
    assert terms(glossary, "I promise it works.", 60) == []
    # Unlocked words do not keep the topic alive.
    assert terms(glossary, KERNEL, 180) == ["kernel"]
    assert terms(glossary, KERNEL, 200) == []


def test_cash_soon_after_cache_is_misheard() -> None:
    glossary = service(IdentityTranslationProvider())
    terms(glossary, "So cache attacks observe a hidden state.", 10)
    assert terms(glossary, "The cash.", 20) == ["cache"]
    assert terms(glossary, "The cash.", 200) == []


def test_misheard_cash_is_cache_only_in_an_it_talk() -> None:
    glossary = service(IdentityTranslationProvider())
    said = "Cash misses are slow, so the cashes keep cashed data."
    assert glossary.translate(transcript(said)).translated_text == said
    terms(glossary, "Docker, Kubernetes and the compiler.", 10)
    result = glossary.translate(transcript(said, segment_end_ms=20_000))
    assert result.translated_text == "Cache misses are slow, so the caches keep cached data."
    assert result.source_text == result.translated_text  # the terms point into this text
    assert [match.canonical_term for match in result.locked_terms] == ["cache miss", "cache"]
    money = "They pay the developers in cash."
    assert glossary.translate(transcript(money, segment_end_ms=30_000)).translated_text == money


def test_unfinished_phrases_do_not_set_the_topic() -> None:
    glossary = service(IdentityTranslationProvider())
    terms(glossary, "Docker, Kubernetes and the compiler.", 10, is_final=False)
    assert terms(glossary, KERNEL, 20) == []


def test_each_phrase_goes_to_the_translator_of_its_language() -> None:
    english = "A closure captures variables from its lexical scope."
    glossary = service(PhraseBook(), others={"ru": IdentityTranslationProvider()})
    assert glossary.translate(transcript(english)).provider_id == "mock"
    russian = glossary.translate(transcript("Ответ уже в кэше.", source_lang="ru"))
    assert russian.translated_text == "Ответ уже в кэше."  # as it was said
    assert [t.canonical_term for t in russian.locked_terms] == ["cache"]
